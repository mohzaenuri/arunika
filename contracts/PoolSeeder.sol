// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// PoolSeeder — creates a Uniswap V3 pool on the HSK testnet factory, initializes
// it at a chosen price, raises the observation cardinality (so TWAP works), and
// seeds liquidity in one call. Used by scripts/seed_pool.py for the demo pool.
//
// Why this exists: the HSK testnet has no NonfungiblePositionManager deployed, and
// pool.mint() pays the pool through a callback the caller must implement. This
// contract implements that callback. The LP position stays owned by this contract
// for the demo (nobody needs to remove it during the hackathon demo).
import {IUniswapV3Pool} from "./interfaces/IUniswapV3Pool.sol";
import {IUniswapV3Factory} from "./interfaces/IUniswapV3Factory.sol";
import {IERC20} from "./interfaces/IERC20.sol";

contract PoolSeeder {
    IUniswapV3Factory public immutable factory;
    address public owner;

    event Seeded(address indexed pool, address token0, address token1, uint128 liquidity);

    constructor(address _factory) {
        factory = IUniswapV3Factory(_factory);
        owner = msg.sender;
    }

    /// @notice Create + initialize + seed a pool. Caller must approve this contract
    /// for amountA/amountB first. Leftover tokens are swept back to the caller.
    function seed(
        address tokenA,
        address tokenB,
        uint24 fee,
        uint160 sqrtPriceX96,
        int24 tickLower,
        int24 tickUpper,
        uint128 liquidity,
        uint256 amountA,
        uint256 amountB
    ) external returns (address pool) {
        require(msg.sender == owner, "not owner");
        IERC20(tokenA).transferFrom(msg.sender, address(this), amountA);
        IERC20(tokenB).transferFrom(msg.sender, address(this), amountB);
        pool = factory.createPool(tokenA, tokenB, fee);
        IUniswapV3Pool(pool).initialize(sqrtPriceX96);
        IUniswapV3Pool(pool).increaseObservationCardinalityNext(16);
        IUniswapV3Pool(pool).mint(address(this), tickLower, tickUpper, liquidity, "");
        emit Seeded(pool, tokenA < tokenB ? tokenA : tokenB, tokenA < tokenB ? tokenB : tokenA, liquidity);
        // Sweep leftovers back.
        uint256 leftA = IERC20(tokenA).balanceOf(address(this));
        uint256 leftB = IERC20(tokenB).balanceOf(address(this));
        if (leftA > 0) IERC20(tokenA).transfer(msg.sender, leftA);
        if (leftB > 0) IERC20(tokenB).transfer(msg.sender, leftB);
    }

    /// @notice Callback from the pool during mint: pay what the pool is owed.
    function uniswapV3MintCallback(uint256 amount0Owed, uint256 amount1Owed, bytes calldata) external {
        address token0 = IUniswapV3Pool(msg.sender).token0();
        address token1 = IUniswapV3Pool(msg.sender).token1();
        if (amount0Owed > 0) IERC20(token0).transfer(msg.sender, amount0Owed);
        if (amount1Owed > 0) IERC20(token1).transfer(msg.sender, amount1Owed);
    }

    function sweep(address token, address to) external {
        require(msg.sender == owner, "not owner");
        IERC20(token).transfer(to, IERC20(token).balanceOf(address(this)));
    }
}
