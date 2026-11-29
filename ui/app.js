const REFRESH_MS = 10000;
const chatlog = document.getElementById('chatlog');

function money(x) { return (x === null || x === undefined) ? '—' : '$' + Number(x).toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2}); }

function addChat(who, text) {
  const div = document.createElement('div');
  div.className = 'msg ' + who;
  div.textContent = (who === 'you' ? 'You: ' : 'Arunika: ') + text;
  chatlog.appendChild(div);
  chatlog.scrollTop = chatlog.scrollHeight;
}

async function refresh() {
  let s;
  try {
    s = await (await fetch('/api/state')).json();
  } catch (e) { return; }
  document.getElementById('status').textContent =
    `${s.network || ''} · vault ${(s.vault || '').slice(0, 10)}… · updated ${s.updated_at || ''}` +
    (s.paused ? ' · PAUSED' : '') + (s.frozen ? ' · FROZEN' : '');
  document.getElementById('nav').textContent = money(s.nav_usd);
  const pnl = document.getElementById('pnl');
  pnl.textContent = money(s.realised_pnl_usd);
  pnl.style.color = (s.realised_pnl_usd || 0) >= 0 ? 'var(--good)' : 'var(--bad)';
  document.getElementById('dailyloss').textContent =
    `${money(s.daily_loss_usd)} / ${money(s.daily_loss_limit_usd)}`;
  document.getElementById('nopen').textContent = (s.positions || []).length;

  const pb = document.querySelector('#positions tbody');
  if (!s.positions || !s.positions.length) {
    pb.innerHTML = '<tr><td colspan="9">No open positions.</td></tr>';
  } else {
    pb.innerHTML = s.positions.map(p => `<tr>
      <td>${p.id}</td><td>${p.base}</td><td>${money(p.entry)}</td><td>${money(p.mark)}</td>
      <td>${money(p.target)}</td><td>${money(p.stop)}</td><td>${money(p.notional_usd)}</td>
      <td style="color:${(p.unrealised_usd || 0) >= 0 ? 'var(--good)' : 'var(--bad)'}">${money(p.unrealised_usd)}</td>
      <td>${p.expires_in}m</td></tr>`).join('');
  }

  const sb = document.querySelector('#scores tbody');
  const scores = s.scores || {};
  if (!Object.keys(scores).length) {
    sb.innerHTML = '<tr><td colspan="7">No scores yet — waiting for the next cycle.</td></tr>';
  } else {
    sb.innerHTML = Object.values(scores).map(sc => `<tr>
      <td>${sc.direction ? '' : ''}${(sc.pool || '').slice(0, 8)}…</td>
      <td>${sc.score ?? '—'}</td><td>${sc.spot ? '$' + Number(sc.spot).toFixed(2) : '—'}</td>
      <td>${sc.twap ? '$' + Number(sc.twap).toFixed(2) : '—'}</td>
      <td>${sc.fair ? '$' + Number(sc.fair).toFixed(2) + ' (' + (sc.fair_src || '') + ')' : '—'}</td>
      <td>${sc.premium_bps !== undefined && sc.premium_bps !== null ? sc.premium_bps + ' bps' : '—'}</td>
      <td>${sc.reason || (sc.score >= 60 ? 'candidate' : 'pass')}</td></tr>`).join('');
  }

  const jb = document.getElementById('journal');
  jb.innerHTML = (s.journal || []).slice().reverse().map(e => `<li>${e}</li>`).join('') || '<li>—</li>';
  document.getElementById('meta').textContent =
    `Vault ${(s.vault || '')} · Agent ${(s.agent || '')} · Testnet only. No mainnet funds.`;
}

document.getElementById('chatform').addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('chatinput');
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  addChat('you', text);
  try {
    const r = await (await fetch('/api/chat', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text})})).json();
    addChat('arunika', r.reply + (r.needs_owner ? ' (needs the owner key)' : ''));
  } catch (err) {
    addChat('arunika', 'The agent is not reachable right now.');
  }
});

refresh();
setInterval(refresh, REFRESH_MS);
