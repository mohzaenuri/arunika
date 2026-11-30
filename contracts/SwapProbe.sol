// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

/// @notice Minimal probe: swap directly against a Uniswap V3 pool, bypassing
/// the router, to isolate whether the POOL's swap works. The caller must
/// approve this contract for tokenIn first; the callback pulls the input
/// from the caller and pays the pool. TESTNET DIAGNOSTIC ONLY.
interface IPool {
    function swap(
        address recipient,
        bool zeroForOne,
        int256 amountSpecified,
        uint160 sqrtPriceLimitX96,
        bytes calldata data
    ) external returns (int256 amount0, int256 amount1);
}

interface IERC20 {
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

contract SwapProbe {
    function probe(
        address pool,
        address tokenIn,
        bool zeroForOne,
        int256 amountSpecified,
        uint160 limit
    ) external returns (int256 a0, int256 a1) {
        return IPool(pool).swap(msg.sender, zeroForOne, amountSpecified, limit, abi.encode(tokenIn, msg.sender));
    }

    function uniswapV3SwapCallback(int256 amount0Delta, int256 amount1Delta, bytes calldata data) external {
        (address tokenIn, address payer) = abi.decode(data, (address, address));
        uint256 amountToPay = amount0Delta > 0 ? uint256(amount0Delta) : uint256(amount1Delta);
        IERC20(tokenIn).transferFrom(payer, msg.sender, amountToPay);
    }
}
