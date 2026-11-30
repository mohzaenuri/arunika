// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// ArunikaVault — on-chain mandate enforcement for the Arunika AI trading agent.
// HSK Chain Horizon Hackathon, Track 1 (AI Agent Trading).
//
// The off-chain agent proposes trades. This vault disposes them: no position opens
// unless every mandate clause holds, in the same transaction as the swap. The agent
// key can only open positions, tighten stops and tighten the mandate. It can never
// withdraw funds or loosen the rules. Only the owner can do that.
//
// Design notes (all verified against HSK Chain mainnet/testnet, 27 Nov 2026):
// - HSKSwap is Uniswap V3 (factory 0x972cA9.. on mainnet, 0x2dC2c21D.. on testnet).
// - The vault swaps DIRECTLY against the pool (no router): HSK's deployed
//   SwapRouter02 is a modified build whose swaps all revert on-chain
//   (verified 29 Nov 2026, testnet). See _swapExactInput.
// - Chainlink feeds on HSK are read-whitelisted: contracts cannot read them. The
//   agent checks Chainlink off-chain as a seatbelt; the vault settles only on the
//   pool's own 5-minute TWAP + live price.
// - The pool fee is stored in the mandate per pool, NOT read from pool.fee():
//   during research the public HSK RPC reverted/returned zero for fee()/getPool()
//   on verified standard pools. TWAP (observe) and spot (slot0) were verified working.
// - v1 is LONG-only (buy base with quote, sell back to quote). A short would need
//   borrowed base; a synthetic short would break "every position is a real swap".

import {TickMath} from "./libraries/TickMath.sol";
import {FullMath} from "./libraries/FullMath.sol";
import {IUniswapV3Pool} from "./interfaces/IUniswapV3Pool.sol";
import {IERC20} from "./interfaces/IERC20.sol";

contract ArunikaVault {
    // ---- Roles ----
    address public owner;
    address public agent;

    // ---- External contracts ----
    IERC20 public immutable quote; // USDT (6 dp) on mainnet, test USDT on testnet

    // ---- Mandate ----
    struct Mandate {
        uint256 maxNotional;      // max quote (raw units) spent per position
        uint256 maxDailyLoss;     // max realised loss per UTC day (quote raw units)
        uint256 maxDrawdownBps;   // NAV vs high-water mark, in bps (1000 = 10%)
        uint256 maxStopBps;       // stop may be at most this far from entry
        uint256 minRewardRiskBps; // target must offer at least this reward/risk
        uint256 cooldownSeconds;  // min seconds between opens
        uint256 maxHorizonSeconds;// max position lifetime
        uint256 maxSpotDevBps;    // spot may deviate from 5-min TWAP by at most this
        uint256 exitSlippageBps;  // max slippage on the closing swap
    }
    Mandate public mandate;

    // ---- Pools ----
    struct PoolInfo {
        bool allowed;
        address base;      // base token (e.g. WETH)
        uint24 fee;        // pool fee tier, stored (3000 = 0.30% on HSKSwap)
        uint8 baseDecimals;
        uint8 quoteDecimals;
        bool baseIsToken0; // derived at registration from pool.token0()
    }
    mapping(address => PoolInfo) public pools; // pool address -> info
    address[] public poolList;

    // ---- Positions (LONG-only in v1) ----
    enum Status { OPEN, CLOSED_TARGET, CLOSED_STOP, CLOSED_EXPIRY, RETRACTED, REVOKED }
    struct Position {
        address pool;
        address base;
        uint256 entryX18;     // entry TWAP, quote per 1 base, 1e18 scale
        uint256 targetX18;    // take-profit price, 1e18 scale
        uint256 stopX18;      // stop-loss price, 1e18 scale
        uint256 expiry;       // unix timestamp
        uint256 notional;     // quote spent (raw units)
        uint256 baseAmount;   // base received (raw units)
        uint256 confidenceBps;// model confidence, 5000..9000
        Status status;
        uint256 openedAt;
    }
    Position[] public positions;
    mapping(address => uint256) public openPositionByPool; // pool -> position id + 1 (0 = none)

    // ---- Risk state ----
    uint256 public highWaterMark;   // NAV (quote raw units) high-water mark
    uint256 public lastOpenAt;
    uint256 public currentDay;      // block.timestamp / 1 days
    uint256 public dailyLoss;       // realised loss this UTC day (quote raw units)
    bool public paused;
    bool public frozen;
    bool private locked;

    // ---- Events ----
    event PositionOpened(uint256 indexed id, address indexed pool, uint256 entryX18, uint256 targetX18, uint256 stopX18, uint256 notional, uint256 confidenceBps);
    event PositionClosed(uint256 indexed id, Status indexed status, uint256 exitX18, int256 realisedPnl);
    event MandateAmended();
    event MandateTightened();
    event StopTightened(uint256 indexed id, uint256 newStopX18);
    event Frozen(uint256 nav, uint256 highWaterMark);
    event Unfrozen();
    event Paused();
    event Unpaused();
    event Deposited(address indexed from, uint256 amount);
    event Withdrawn(address indexed to, uint256 amount);
    event AgentSet(address indexed agent);

    modifier onlyOwner() { require(msg.sender == owner, "not owner"); _; }
    modifier onlyAgent() { require(msg.sender == agent, "not agent"); _; }
    modifier nonReentrant() { require(!locked, "reentrancy"); locked = true; _; locked = false; }

    constructor(address _quote, address _agent, Mandate memory _mandate) {
        owner = msg.sender;
        quote = IERC20(_quote);
        agent = _agent;
        mandate = _mandate;
        currentDay = block.timestamp / 1 days;
    }

    // ---- Owner functions ----

    function setAgent(address _agent) external onlyOwner {
        agent = _agent;
        emit AgentSet(_agent);
    }

    function registerPool(address pool, address base, uint24 fee, uint8 baseDecimals, uint8 quoteDecimals) external onlyOwner {
        require(pool != address(0) && base != address(0), "zero address");
        if (!pools[pool].allowed) poolList.push(pool);
        bool baseIsToken0 = IUniswapV3Pool(pool).token0() == base;
        pools[pool] = PoolInfo({allowed: true, base: base, fee: fee, baseDecimals: baseDecimals, quoteDecimals: quoteDecimals, baseIsToken0: baseIsToken0});
    }

    function unregisterPool(address pool) external onlyOwner {
        pools[pool].allowed = false;
    }

    function amendMandate(Mandate calldata m) external onlyOwner {
        mandate = m;
        emit MandateAmended();
    }

    function pause() external onlyOwner { paused = true; emit Paused(); }
    function unpause() external onlyOwner { paused = false; emit Unpaused(); }
    function unfreeze() external onlyOwner { frozen = false; emit Unfrozen(); }

    function deposit(uint256 amount) external onlyOwner nonReentrant {
        require(amount > 0, "zero amount");
        require(quote.transferFrom(msg.sender, address(this), amount), "transfer failed");
        _rollDay();
        uint256 navNow = _nav();
        if (navNow > highWaterMark) highWaterMark = navNow;
        emit Deposited(msg.sender, amount);
    }

    /// @notice Withdraw only the free balance: funds locked in open positions stay.
    function withdraw(uint256 amount) external onlyOwner nonReentrant {
        uint256 free = _freeBalance();
        require(amount <= free, "locked funds");
        require(quote.transfer(msg.sender, amount), "transfer failed");
        emit Withdrawn(msg.sender, amount);
    }

    function revoke(uint256 id) external onlyOwner nonReentrant {
        Position storage p = positions[id];
        require(p.status == Status.OPEN, "not open");
        _close(id, Status.REVOKED);
    }

    // ---- Direct pool swaps (no router) ----
    // HSK's deployed SwapRouter02 is a modified build: its exactInputSingle
    // takes a 7-field struct (no amountOutMinimum, selector 0x04e45aaf) and
    // every swap through it reverts on-chain (verified 29 Nov 2026, testnet:
    // both the standard 8-field and the 7-field call revert). The vault
    // therefore swaps directly against the pool and pays the input token
    // itself in uniswapV3SwapCallback. The pool only calls the callback on
    // msg.sender of swap(), i.e. this vault during its own _swapExactInput;
    // the callback additionally requires the caller to be a registered pool.
    function uniswapV3SwapCallback(int256 amount0Delta, int256 amount1Delta, bytes calldata data) external {
        require(pools[msg.sender].allowed, "not pool");
        address tokenIn = abi.decode(data, (address));
        uint256 amountToPay = amount0Delta > 0 ? uint256(amount0Delta) : uint256(amount1Delta);
        require(IERC20(tokenIn).transfer(msg.sender, amountToPay), "callback pay failed");
    }

    /// @notice Exact-input swap against a registered pool, paid from this
    /// vault's balance in the callback. A limit of 0 means "no limit" and is
    /// translated to the nearest extreme tick price (the pool rejects 0).
    /// Slippage is enforced by the caller via amountOutMinimum checks.
    function _swapExactInput(address pool, address tokenIn, address tokenOut, uint256 amountIn, uint160 sqrtPriceLimitX96)
        internal returns (uint256 amountOut)
    {
        bool zeroForOne = tokenIn < tokenOut;
        if (sqrtPriceLimitX96 == 0) {
            sqrtPriceLimitX96 = zeroForOne
                ? TickMath.MIN_SQRT_RATIO + 1
                : TickMath.MAX_SQRT_RATIO - 1;
        }
        (int256 amount0Delta, int256 amount1Delta) = IUniswapV3Pool(pool).swap(
            address(this), zeroForOne, int256(amountIn), sqrtPriceLimitX96, abi.encode(tokenIn)
        );
        amountOut = uint256(zeroForOne ? -amount1Delta : -amount0Delta);
    }

    // ---- Agent functions ----

    /// @notice Open a LONG position. Every mandate clause is checked here, in the
    /// same transaction as the swap. If anything fails, nothing happens.
    function openPosition(
        address pool,
        uint256 targetX18,
        uint256 stopX18,
        uint256 expiry,
        uint256 confidenceBps,
        uint256 amountIn,
        uint256 amountOutMinimum
    ) external onlyAgent nonReentrant returns (uint256 id) {
        require(!paused && !frozen, "paused/frozen");
        PoolInfo memory info = pools[pool];
        require(info.allowed, "pool not allowed");
        require(amountIn > 0 && amountIn <= mandate.maxNotional, "notional");
        require(block.timestamp >= lastOpenAt + mandate.cooldownSeconds, "cooldown");
        require(openPositionByPool[pool] == 0, "one open per pool");
        require(expiry > block.timestamp && expiry <= block.timestamp + mandate.maxHorizonSeconds, "horizon");
        require(confidenceBps >= 5000 && confidenceBps <= 9000, "confidence");
        _rollDay();
        require(dailyLoss < mandate.maxDailyLoss, "daily loss limit");

        // Price reads: 5-min TWAP + live spot from the pool itself.
        uint256 twapX18 = _twapX18(pool, info);
        uint256 spotX18 = _spotX18(pool, info);
        require(_bpsDiff(spotX18, twapX18) <= mandate.maxSpotDevBps, "spot spike");

        // Stop inside the cap, reward/risk at least the minimum.
        require(stopX18 < twapX18, "stop above entry");
        uint256 risk = twapX18 - stopX18;
        require(targetX18 > twapX18, "target below entry");
        uint256 reward = targetX18 - twapX18;
        require(risk * 10000 / twapX18 <= mandate.maxStopBps, "stop too wide");
        // reward/risk as a percentage: 150 = 1.5:1. (reward*10000/risk would be
        // in bps-of-ratio and would make any ratio >= 1.5% pass — wrong scale.)
        require(reward * 100 / risk >= mandate.minRewardRiskBps, "reward/risk");

        // Fee-aware expectancy: p*(reward - fee) > (1-p)*(risk + fee).
        // Fee = round-trip pool fee on the notional, in price bps of entry.
        uint256 feeBps = uint256(info.fee) * 2 / 100; // fee tier 3000 -> 60 bps round trip
        uint256 rewardNet = reward > twapX18 * feeBps / 10000 ? reward - twapX18 * feeBps / 10000 : 0;
        uint256 riskGross = risk + twapX18 * feeBps / 10000;
        require(confidenceBps * rewardNet > (10000 - confidenceBps) * riskGross, "negative expectancy");

        // Execute the swap: quote -> base, directly against the pool.
        uint256 baseOut = _swapExactInput(pool, address(quote), info.base, amountIn, 0);
        require(baseOut >= amountOutMinimum, "slippage");
        require(baseOut > 0, "zero output");

        id = positions.length;
        positions.push(Position({
            pool: pool,
            base: info.base,
            entryX18: twapX18,
            targetX18: targetX18,
            stopX18: stopX18,
            expiry: expiry,
            notional: amountIn,
            baseAmount: baseOut,
            confidenceBps: confidenceBps,
            status: Status.OPEN,
            openedAt: block.timestamp
        }));
        openPositionByPool[pool] = id + 1;
        lastOpenAt = block.timestamp;
        emit PositionOpened(id, pool, twapX18, targetX18, stopX18, amountIn, confidenceBps);
    }

    /// @notice Agent may only move the stop TOWARD the entry, never away.
    function tightenStop(uint256 id, uint256 newStopX18) external onlyAgent {
        Position storage p = positions[id];
        require(p.status == Status.OPEN, "not open");
        require(newStopX18 > p.stopX18 && newStopX18 < p.entryX18, "only toward entry");
        p.stopX18 = newStopX18;
        emit StopTightened(id, newStopX18);
    }

    /// @notice Agent may only tighten the mandate: every field equal-or-stricter.
    function tightenMandate(Mandate calldata m) external onlyAgent {
        Mandate storage cur = mandate;
        require(m.maxNotional <= cur.maxNotional, "notional");
        require(m.maxDailyLoss <= cur.maxDailyLoss, "daily loss");
        require(m.maxDrawdownBps <= cur.maxDrawdownBps, "drawdown");
        require(m.maxStopBps <= cur.maxStopBps, "stop");
        require(m.minRewardRiskBps >= cur.minRewardRiskBps, "reward/risk");
        require(m.cooldownSeconds >= cur.cooldownSeconds, "cooldown");
        require(m.maxHorizonSeconds <= cur.maxHorizonSeconds, "horizon");
        require(m.maxSpotDevBps <= cur.maxSpotDevBps, "spot dev");
        require(m.exitSlippageBps <= cur.exitSlippageBps, "slippage");
        mandate = m;
        emit MandateTightened();
    }

    function retract(uint256 id) external onlyAgent nonReentrant {
        Position storage p = positions[id];
        require(p.status == Status.OPEN, "not open");
        _close(id, Status.RETRACTED);
    }

    // ---- Permissionless settlement ----
    // Anyone may close a position whose level is reached. Target/expiry need TWAP +
    // spot to agree (and a calm pool for expiry); the stop never waits.

    function closePosition(uint256 id) external nonReentrant {
        Position storage p = positions[id];
        require(p.status == Status.OPEN, "not open");
        PoolInfo memory info = pools[p.pool];
        uint256 twapX18 = _twapX18(p.pool, info);
        uint256 spotX18 = _spotX18(p.pool, info);

        if (block.timestamp >= p.expiry) {
            require(_bpsDiff(spotX18, twapX18) <= mandate.maxSpotDevBps, "pool not calm");
            _close(id, Status.CLOSED_EXPIRY);
        } else if (twapX18 <= p.stopX18 || spotX18 <= p.stopX18) {
            _close(id, Status.CLOSED_STOP);
        } else if (twapX18 >= p.targetX18 && spotX18 >= p.targetX18) {
            _close(id, Status.CLOSED_TARGET);
        } else {
            revert("no level reached");
        }
    }

    function _close(uint256 id, Status status) internal {
        Position storage p = positions[id];
        PoolInfo memory info = pools[p.pool];
        uint256 exitX18 = _twapX18(p.pool, info);

        // Closing swap: base -> quote. The slippage bound is relative to the
        // expected output AT THE EXIT PRICE (not the notional): a stop-loss exit
        // legitimately returns less than the notional, and must not revert.
        uint256 expectedOut = FullMath.mulDiv(
            FullMath.mulDiv(p.baseAmount, exitX18, 10 ** info.baseDecimals),
            10 ** info.quoteDecimals,
            1e18
        );
        uint256 minOut = expectedOut * (10000 - mandate.exitSlippageBps) / 10000;
        uint256 quoteOut = _swapExactInput(p.pool, p.base, address(quote), p.baseAmount, 0);
        require(quoteOut >= minOut, "slippage");

        int256 pnl = int256(quoteOut) - int256(p.notional);
        p.status = status;
        openPositionByPool[p.pool] = 0;
        _rollDay();
        if (pnl < 0) dailyLoss += uint256(-pnl);
        uint256 navNow = _nav();
        if (navNow > highWaterMark) {
            highWaterMark = navNow;
        } else if (highWaterMark > 0 && (highWaterMark - navNow) * 10000 / highWaterMark > mandate.maxDrawdownBps) {
            frozen = true;
            emit Frozen(navNow, highWaterMark);
        }
        emit PositionClosed(id, status, exitX18, pnl);
    }

    // ---- Views ----

    function positionCount() external view returns (uint256) { return positions.length; }

    function freeBalance() external view returns (uint256) { return _freeBalance(); }

    function nav() external view returns (uint256) { return _nav(); }

    function poolCount() external view returns (uint256) { return poolList.length; }

    function isOpen(uint256 id) external view returns (bool) {
        return id < positions.length && positions[id].status == Status.OPEN;
    }

    // ---- Internal helpers ----

    function _freeBalance() internal view returns (uint256) {
        uint256 lockedQuote;
        for (uint256 i = 0; i < positions.length; i++) {
            if (positions[i].status == Status.OPEN) lockedQuote += positions[i].notional;
        }
        uint256 bal = quote.balanceOf(address(this));
        return bal > lockedQuote ? bal - lockedQuote : 0;
    }

    /// @notice NAV = free quote + open positions marked at TWAP. A pool whose TWAP
    /// cannot be read (observation cardinality <= 1) is marked at its entry price,
    /// so NAV never reverts on a data problem.
    function _nav() internal view returns (uint256) {
        uint256 total = quote.balanceOf(address(this));
        for (uint256 i = 0; i < positions.length; i++) {
            if (positions[i].status == Status.OPEN) {
                Position storage p = positions[i];
                PoolInfo memory info = pools[p.pool];
                uint256 markX18 = p.entryX18;
                (, , , uint16 cardinality, , , ) = IUniswapV3Pool(p.pool).slot0();
                if (cardinality > 1) markX18 = _twapX18View(p.pool, info);
                // Value in quote RAW units: base * priceX18 * 10^quoteDec / (10^baseDec * 1e18).
                uint256 value = FullMath.mulDiv(
                    FullMath.mulDiv(p.baseAmount, markX18, 10 ** info.baseDecimals),
                    10 ** info.quoteDecimals,
                    1e18
                );
                total += value;
            }
        }
        return total;
    }

    function _rollDay() internal {
        uint256 day = block.timestamp / 1 days;
        if (day != currentDay) {
            currentDay = day;
            dailyLoss = 0;
        }
    }

    function _bpsDiff(uint256 a, uint256 b) internal pure returns (uint256) {
        if (a >= b) return (a - b) * 10000 / b;
        return (b - a) * 10000 / b;
    }

    /// @notice 5-minute TWAP price, quote per 1 base, 1e18 scale.
    function _twapX18(address pool, PoolInfo memory info) internal view returns (uint256) {
        return _twapX18View(pool, info);
    }

    function _twapX18View(address pool, PoolInfo memory info) internal view returns (uint256) {
        IUniswapV3Pool p = IUniswapV3Pool(pool);
        (, , , uint16 cardinality, , , ) = p.slot0();
        require(cardinality > 1, "no TWAP observations");
        uint32[] memory secondsAgos = new uint32[](2);
        secondsAgos[0] = 300;
        secondsAgos[1] = 0;
        (int56[] memory tickCumulatives, ) = p.observe(secondsAgos);
        int56 diff = tickCumulatives[1] - tickCumulatives[0];
        int24 meanTick = int24(diff / 300);
        // Round toward -infinity for negative diffs (Uniswap OracleLibrary behaviour).
        if (diff < 0 && diff % 300 != 0) meanTick -= 1;
        uint160 sqrtP = TickMath.getSqrtRatioAtTick(meanTick);
        return _priceX18(sqrtP, info);
    }

    /// @notice Live spot price from slot0, quote per 1 base, 1e18 scale.
    function _spotX18(address pool, PoolInfo memory info) internal view returns (uint256) {
        (uint160 sqrtP, , , , , , ) = IUniswapV3Pool(pool).slot0();
        return _priceX18(sqrtP, info);
    }

    /// @notice Convert sqrtPriceX96 to a human price (quote per 1 base), 1e18 scale.
    /// price_raw = sqrtP^2 / 2^192 (token1 raw per token0 raw). When the base is
    /// token0: human = price_raw * 10^(baseDec-quoteDec). When the base is token1
    /// (possible on testnet pools with random token addresses): the price inverts.
    /// Computed in FullMath steps to avoid truncation when price_raw < 1.
    function _priceX18(uint160 sqrtP, PoolInfo memory info) internal pure returns (uint256) {
        if (info.baseIsToken0) {
            uint256 r = FullMath.mulDiv(sqrtP, sqrtP, 1 << 96);
            uint256 exp = 18 + uint256(info.baseDecimals) - uint256(info.quoteDecimals);
            return FullMath.mulDiv(r, 10 ** exp, 1 << 96);
        }
        // base is token1: priceX18 = 2^192 * 10^(baseDec-quoteDec) * 1e18 / sqrtP^2
        int256 delta = int256(uint256(info.baseDecimals)) - int256(uint256(info.quoteDecimals));
        if (delta >= 0) {
            uint256 t = FullMath.mulDiv(1 << 192, 10 ** uint256(delta), sqrtP);
            return FullMath.mulDiv(t, 1e18, sqrtP);
        } else {
            uint256 t = FullMath.mulDiv(1 << 192, 1e18, sqrtP);
            return FullMath.mulDiv(t, 1, uint256(sqrtP) * (10 ** uint256(-delta)));
        }
    }
}
