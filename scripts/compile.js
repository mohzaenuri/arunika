// Compile contracts/**/*.sol with solc-js. All imports are relative (vendored
// libraries + minimal interfaces under contracts/); nothing comes from node_modules.
// Outputs build/<Contract>.json (abi + bytecode) and agent/vault_abi.json.
// Usage: npm run compile
const solc = require('solc');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const CONTRACTS = path.join(ROOT, 'contracts');

function findImports(importPath) {
  const tries = [
    path.join(CONTRACTS, importPath),
    path.join(ROOT, importPath),
  ];
  for (const t of tries) {
    if (fs.existsSync(t)) return { contents: fs.readFileSync(t, 'utf8') };
  }
  return { error: 'import not found: ' + importPath };
}

// Collect every .sol under contracts/, keyed by its path relative to contracts/
// so relative imports ("./libraries/TickMath.sol") resolve.
const sources = {};
(function walk(dir, prefix) {
  for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
    if (f.isDirectory()) walk(path.join(dir, f.name), prefix + f.name + '/');
    else if (f.name.endsWith('.sol')) {
      sources[prefix + f.name] = { content: fs.readFileSync(path.join(dir, f.name), 'utf8') };
    }
  }
})(CONTRACTS, '');

const input = {
  language: 'Solidity',
  sources,
  settings: {
    optimizer: { enabled: true, runs: 200 },
    viaIR: true, // ArunikaVault.openLong hits "stack too deep" without it
    outputSelection: { '*': { '*': ['abi', 'evm.bytecode.object'] } },
  },
};

const output = JSON.parse(solc.compile(JSON.stringify(input), { import: findImports }));
const errors = (output.errors || []).filter((e) => e.severity === 'error');
if (errors.length) {
  for (const e of errors) console.error(e.formattedMessage || e.message);
  process.exit(1);
}
for (const w of (output.errors || []).filter((e) => e.severity === 'warning')) {
  console.warn('warning:', w.formattedMessage || w.message);
}

fs.mkdirSync(path.join(ROOT, 'build'), { recursive: true });
for (const [file, contracts] of Object.entries(output.contracts)) {
  for (const [name, c] of Object.entries(contracts)) {
    const artifact = { contractName: name, abi: c.abi, bytecode: '0x' + c.evm.bytecode.object };
    fs.writeFileSync(path.join(ROOT, 'build', name + '.json'), JSON.stringify(artifact, null, 2));
    console.log('built', name, 'from', file);
    if (name === 'ArunikaVault') {
      fs.writeFileSync(path.join(ROOT, 'agent', 'vault_abi.json'), JSON.stringify(c.abi, null, 2));
      console.log('wrote agent/vault_abi.json');
    }
  }
}
