// The Shade page. It talks only to the small server on this computer.
const $ = (q, e = document) => e.querySelector(q), $$ = (q, e = document) => [...e.querySelectorAll(q)]
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])
const cap = t => t ? t[0].toUpperCase() + t.slice(1) : ''
const low = t => /^[A-Z][a-z]/.test(t || '') ? t[0].toLowerCase() + t.slice(1) : t // Inside a sentence. AI stays AI.
const NAME = { claude: 'Claude Code', codex: 'Codex' }
const still = matchMedia('(prefers-reduced-motion: reduce)').matches
const key = location.hash.slice(1)
const S = { data: null, agent: null, tab: 'home', step: 0, again: false, other: null, copied: false, pick: false, chose: false, may: null, queue: null, words: false, note: 0, list: 'on', open: null, fix: null, speed: {}, sel: null, at: 0, side: 'no', full: false, edit: null, job: '', hit: null, learned: false, away: false }

// Talking to Shade

async function call(body) {
  let answer
  try {
    answer = await fetch(body ? '/api/do' : '/api/state', { method: body ? 'POST' : 'GET', headers: { 'X-Shade-Key': key }, body: body && JSON.stringify(body) })
  } catch { throw Error('Shade is asleep. Open it again from its icon.') }
  const out = await answer.json().catch(() => ({ error: 'Shade gave no answer. Try again.' }))
  if (!answer.ok) throw Error(out.error)
  return out
}
function take(next) {
  const before = S.data; S.data = next
  next.hosts.forEach(h => { NAME[h.id] = h.name })
  S.agent = S.agent && next.agents.includes(S.agent) ? S.agent : next.agents.includes(next.job.agent) ? next.job.agent : next.agents[0]
  if (!next.books.some(b => b.id === S.sel)) S.sel = (next.books.find(b => b.proof?.fixes?.length) || next.books.find(b => b.proof?.plain) || next.books[0])?.id
  if (!before) return
  if (before.job.status === 'running' && next.job.status !== 'running') {
    S.away = false
    if (next.job.status === 'done' && next.job.made) { S.learned = true; S.at = 0; S.queue = null }
    else if (next.job.status === 'failed' && next.books.length) toast(next.job.note || 'The study did not finish. Try it again.')
  }
  if (before.test.status === 'running' && next.test.status !== 'running') {
    if (next.test.status === 'done') { S.at = 0; S.full = false; if (S.tab === 'sides') S.sel = next.test.id; else toast(`The test of ${low(book(next.test.id)?.kind)} is done. See it in Playbooks.`) }
    else toast(next.test.note)
  }
}
async function run(body) {
  try { const out = await call(body); take(out.state); render(); soon(); return out } catch (error) { toast(error.message) }
}
let timer, failed = 0
function soon() {
  clearTimeout(timer)
  const busy = S.data && (S.data.job.status === 'running' || S.data.test.status === 'running')
  timer = setTimeout(refresh, busy ? 1500 : 60000)
}
async function refresh() {
  try {
    const next = await call(), same = JSON.stringify(next) === JSON.stringify(S.data); failed = 0
    if (!same) { take(next); if (S.edit == null && !S.fix && !S.words && !document.activeElement?.matches('input,textarea')) render() }
  } catch (error) { if (!S.data) return lost(error.message); if (++failed === 2) toast(error.message) }
  soon()
}
const lost = why => { $('#app').innerHTML = `<section class="moon"><h1>Shade is asleep</h1><p>${esc(why)}</p></section>`; place() }
addEventListener('focus', () => S.data && refresh())

const book = (id = S.sel) => S.data.books.find(b => b.id === id)
const testing = () => S.data.test.status === 'running' ? S.data.test.id : null
const times = n => n === 1 ? 'once' : n === 2 ? 'twice' : n + ' times'
const day = d => new Date(d.length > 10 ? d : d + 'T12:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
const many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`
const arrow = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>'

function view() {
  const { job, welcomed } = S.data
  if (job.status === 'running' && !S.away) return 'study'
  if (S.learned) return 'learned'
  if (S.other != null) return 'other'
  if (S.pick) return 'pick'
  return !welcomed || S.again ? 'start' : 'home'
}
// Learned rules the person has not said yes to. The ones they said most come first, one from each kind of work.
const unsure = () => S.data.books.filter(b => b.on).flatMap(b => b.points.filter(p => !p.sure).map(p => ({ book: b.id, do: p.do, times: p.times }))).sort((a, b) => b.times - a.times || a.do.length - b.do.length)
function line() {
  const all = unsure(), out = []
  for (const p of all) if (out.length < 8 && !out.some(x => x.book === p.book || x.do === p.do)) out.push(p)
  for (const p of all) if (out.length < 8 && !out.some(x => x.do === p.do)) out.push(p)
  return out
}
const allowed = () => S.may ||= { read: !!S.data.agents.length && !S.data.books.length, link: S.data.hosts.some(h => h.here), hear: true }
const names = list => list.length > 1 ? list.slice(0, -1).join(', ') + ' and ' + list.at(-1) : list[0] || ''
const live = () => S.data.hosts.filter(h => h.on).map(h => h.name)
const who = on => on.length > 2 ? `Your ${on.length} agents` : names(on)
const ago = when => {
  const n = (Date.now() - new Date(when)) / 6e4
  return n < 1 ? 'just now' : n < 60 ? many(Math.floor(n), 'minute') + ' ago' : n < 1440 ? many(Math.floor(n / 60), 'hour') + ' ago' : many(Math.floor(n / 1440), 'day') + ' ago'
}
const sw = (on, name, data) => `<button class="switch" role="switch" aria-checked="${!!on}" aria-label="${name}" ${data}><i></i></button>`
const pickOne = (name, act, now, rows) => `<div class="seg" role="radiogroup" aria-label="${name}">${rows.map(([v, text]) => `<button role="radio" aria-checked="${now === v}" data-act="${act}" data-v="${v}">${text}</button>`).join('')}</div>`
const ICON = {
  home: '<path d="M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5h-5v5H5a1 1 0 0 1-1-1z"/>',
  rules: '<path d="m4 7 1.6 1.6L8.6 5.5M4 16.5l1.6 1.6 3-3.1M12.5 7.5H20M12.5 17H20"/>',
  books: '<path d="M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.500-6 0-8 1.5zM12 6.5v13"/>',
  checks: '<path d="M3 12s3.3-6 9-6 9 6 9 6-3.3 6-9 6-9-6-9-6z"/><circle cx="12" cy="12" r="2.6"/>',
  settings: '<path d="M4 8h9M19 8h1M4 16h1M11 16h9"/><circle cx="16" cy="8" r="2.5"/><circle cx="8" cy="16" r="2.5"/>',
}
const PLACES = [['home', 'Home'], ['rules', 'Rules'], ['books', 'Playbooks'], ['checks', 'Page checks'], ['settings', 'Settings']]
const icon = n => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[n]}</svg>`

// Screens

const screens = {
  start() {
    const { hosts, agents, job, books } = S.data, n = S.step
    const top = n ? `<p class="under">Step ${n} of 3</p>` : ''
    const back = n ? '<button class="text" data-act="prev">Back</button>' : ''
    if (n === 0) return `<section class="moon"><h1>Stop saying it twice</h1><p>Shade learns how you like work done. Then it tells every agent you use, so you say it once.</p><button class="main" data-act="next">Get started</button></section>`
    if (n === 1) {
      const found = hosts.filter(h => h.here), on = found.filter(h => h.on), may = allowed(), other = agents.find(a => a !== S.agent)
      const row = (k, title, under) => `<li><span>${title}<small>${under}</small></span>${sw(may[k], title, `data-act="may" data-k="${k}"`)}</li>`
      return `<section class="moon ask">${top}<h1>May Shade learn from you?</h1><ul class="hosts">
      ${agents.length ? row('read', 'Read all your past chats', books.length ? 'It read them before. Turn this on to read again.' : `From ${names(agents.map(a => NAME[a]))}, to learn what you like`) : ''}
      ${found.length ? row('link', found.length > 1 ? `Connect to your ${found.length} agents` : `Connect to ${found[0].name}`, S.chose || on.length === found.length ? `On in ${on.length > 2 || !on.length ? `${on.length} of ${found.length}` : names(on.map(h => h.name))}` : 'So each of them gets your rules') : ''}
      ${row('hear', 'Note new corrections', 'While you work. You decide what becomes a rule.')}</ul>
      <p class="small">${may.read ? `To find what you like, parts of your messages go to your own ${NAME[S.agent]} account. Shade first hides the passwords and keys it can spot.${other ? ` <button class="inline" data-act="agent" data-v="${other}">Use ${NAME[other]}</button>` : ''}` : 'You can change each of these later in Settings.'}</p>
      <button class="main" data-act="allow">${may.read || may.link || may.hear ? 'Allow' : 'Continue'}</button>
      <div class="pair">${back}<button class="text" data-act="pick">${found.length ? 'Choose agents' : 'Name my agent'}</button></div></section>`
    }
    if (n === 3) return `<section class="moon">${top}<h1>Tell Shade one rule</h1><form class="say" data-form="first"><input id="first" autocomplete="off" maxlength="160" placeholder="Something you often tell your agent" aria-label="Your first rule"></form>
    <div class="ideas">${['Keep answers short', 'Never use em dashes', 'Test it before you say it is done'].map(x => `<button data-act="idea" data-v="${x}">${x}</button>`).join('')}</div>
    <div class="pair">${back}<button class="text" data-act="go">Skip</button><button class="main" data-act="first">Save it</button></div></section>`
    const note = job.status === 'failed' || job.status === 'done' && !books.length ? job.note : ''
    if (books.length) return `<section class="moon">${top}<h1>Shade has read your chats</h1><p>It knows ${many(books.length, 'kind')} of your work. See what you ask for most.</p><button class="main" data-act="show">Show me</button><div class="pair">${back}<button class="text" data-act="study">Read my newest chats</button></div></section>`
    if (!agents.length) return `<section class="moon">${top}<h1>Shade learns as you work</h1><p>To read past chats, Shade needs Claude Code or Codex on this computer. Without them, you add the rules yourself.</p><div class="pair">${back}<button class="main" data-act="next">Add a rule</button></div></section>`
    return `<section class="moon">${top}<h1>Let Shade read your past chats</h1><p>It finds what you keep asking for, so you do not have to remember it.</p>
    ${agents.length > 1 ? pickOne('Which agent reads your chats', 'agent', S.agent, agents.map(a => [a, NAME[a]])) : ''}<button class="main" data-act="study">Read my chats</button><p class="small">${note ? esc(note) : `It reads Claude Code and Codex chats. Parts of your messages go to your own ${NAME[S.agent]}. It takes a few minutes.`}</p>
    <div class="pair">${back}<button class="text" data-act="next">Not now</button></div></section>`
  },
  pick() {
    const found = S.data.hosts.filter(h => h.here)
    return `<section class="moon"><h1>${found.length > 1 ? `Shade found ${found.length} agents here` : `Shade found ${found[0].name}`}</h1><ul class="hosts ${found.length > 3 ? 'wide' : ''}">${found.map(h => `<li><span>${h.name}</span>${sw(h.on, `Use Shade in ${h.name}`, `data-act="link" data-id="${h.id}"`)}</li>`).join('')}</ul>
    <p class="small">An agent that is on gets your rules, through its own settings.</p><button class="main" data-act="picked">Done</button><div class="pair"><button class="text" data-act="other">Add another agent</button></div></section>`
  },
  other() {
    const h = S.data.hosts.find(x => x.id === S.other)
    if (h) return `<section class="moon"><h1>Give this line to ${h.name}</h1><p>Shade does not know its settings. Paste this in its instructions or rules, once.</p><p class="paste" id="paste">${esc(h.paste)}</p><button class="main" data-act="copy">${S.copied ? 'Copied' : 'Copy the line'}</button><div class="pair"><button class="text" data-act="shut">Done</button></div></section>`
    return `<section class="moon"><h1>Which agent do you use?</h1><form class="say" data-form="named"><input id="named" autocomplete="off" maxlength="30" placeholder="Type its name" aria-label="The name of your agent"></form>
    <div class="ideas">${S.data.hosts.filter(x => !x.here && !x.full).slice(0, 6).map(x => `<button data-act="named" data-v="${x.name}">${x.name}</button>`).join('')}</div>
    <div class="pair"><button class="text" data-act="shut">Back</button><button class="main" data-act="named">Add it</button></div></section>`
  },
  study() {
    const { messages, kinds, written = 0 } = S.data.job
    const now = kinds ? `Writing down how you like your ${esc(low(kinds[Math.min(written, kinds.length - 1)]))}` : messages ? 'Finding the work you do most' : 'Reading your past chats'
    return `<section class="moon"><div class="big">${messages ? messages.toLocaleString('en-US') : ''}</div>${messages ? '<p class="under">of your messages read</p>' : '<h1>Reading</h1>'}
    <p class="now" aria-live="polite">${now}${kinds ? `<br><span>${Math.min(written + 1, kinds.length)} of ${kinds.length}</span>` : ''}</p>
    <div class="pair"><button class="text" data-act="away">Use Shade while it reads</button><button class="text" data-act="stop">Stop</button></div></section>`
  },
  learned() {
    const q = S.queue ||= line(), n = S.at, c = q[n], b = c && book(c.book), p = b?.points.find(x => x.do === c.do)
    const first = !S.data.welcomed || S.again, total = S.data.books.filter(x => x.on).reduce((sum, x) => sum + x.points.length, 0)
    if (!p) {
      const yes = q.filter(x => x.said === 'yes').length, no = q.filter(x => x.said === 'no').length, left = unsure().length
      return `<section class="moon"><h1>${yes || no ? 'Thank you, that helps' : 'Shade is ready'}</h1><p>${yes || no ? `You kept ${yes} and removed ${no}. ` : ''}${left ? `Your agents also use ${many(left, 'rule')} you have not checked. See Playbooks.` : `Your agents now use ${many(total, 'rule')} from you.`}</p><button class="main" data-act="go">Open Shade</button>${left && (yes || no) ? '<div class="pair"><button class="text" data-act="show">Check more</button></div>' : ''}</section>`
    }
    const said = p.proof, top = `<p class="under">${first ? 'Step 3 of 3, r' : 'R'}ule ${n + 1} of ${q.length}</p>`
    if (S.words) return `<section class="moon card-one">${top}<textarea aria-label="Change this rule" maxlength="180" rows="4" data-save="yes">${esc(p.do)}</textarea><div class="pair"><button class="text" data-act="unword">Cancel</button><button class="main" data-act="yes">Save and keep</button></div></section>`
    return `<section class="moon card-one">${top}<p class="small">Shade thinks you want this. Is it right?</p><h1>${esc(p.do)}</h1>
    <p class="small">${esc(cap(b.kind))}, from ${many(p.times, 'message')}${said ? `. You wrote:<q>${esc(said.length > 110 ? said.slice(0, 108).replace(/\s\S*$/, '') + ' ...' : said)}</q>` : ''}</p>
    <div class="pair"><button class="soft" data-act="no">No, remove it</button><button class="main" data-act="yes">Yes, keep it</button></div>
    <div class="pair"><button class="text" data-act="word">Change the words</button><button class="text" data-act="enough">Finish now</button></div></section>`
  },
  home() {
    if (S.tab === 'sides') return `<header><button class="text back" data-act="tab" data-v="books"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14.5 6-6 6 6 6"/></svg>Playbooks</button></header>` + sides()
    const waiting = S.data.rules.filter(r => r.status === 'new').length, on = live()
    const more = { home: waiting }
    return `<div class="shell"><nav class="side-nav" aria-label="Main"><b>Shade</b>${PLACES.map(([v, name]) => `<button data-act="tab" data-v="${v}" ${S.tab === v ? 'aria-current="page"' : ''}>${icon(v)}<span>${name.replace('Page checks', '<u>Page </u>checks')}</span>${more[v] ? `<em aria-label="${more[v]} waiting">${more[v]}</em>` : ''}</button>`).join('')}
    <p>${S.data.settings.paused ? 'Shade is paused' : on.length ? `On in ${on.length > 2 ? on.length + ' agents' : names(on)}` : 'Not connected'}</p></nav>
    ${S.tab === 'books' ? S.data.books.length ? books(book()) : noBooks() : `<section class="page" data-keep="${S.tab}">${pages[S.tab]()}</section>`}</div>`
  },
}
const pages = {
  home() {
    const { rules, books, hosts, settings, days } = S.data, on = live()
    const known = rules.filter(r => r.status === 'on').length + books.filter(b => b.on).reduce((n, b) => n + b.points.length, 0)
    const title = settings.paused ? 'Shade is paused' : !on.length ? 'Connect an agent to start' : known ? `${who(on)} ${on.length > 1 ? 'know' : 'knows'} ${many(known, 'rule')} from you` : `${who(on)} ${on.length > 1 ? 'are' : 'is'} ready to learn from you`
    const last = hosts.filter(h => h.on && h.seen).sort((a, b) => a.seen < b.seen ? 1 : -1)[0]
    const under = settings.paused ? 'Your agents get no rules now.' : !on.length ? 'Shade works inside the agents you already use.' : last ? `Last used in ${NAME[last.id]} ${ago(last.seen)}.` : `Start a new chat in ${on.length > 2 ? 'one of them' : names(on)}.`
    const go = settings.paused ? '<button class="main" data-act="set" data-k="paused">Turn Shade on</button>' : !on.length ? '<button class="main" data-act="tab" data-v="settings">Connect an agent</button>' : ''
    return `<div class="top-line"><h1>${title}</h1><p>${under}</p>${go}${S.data.job.status === 'running' ? '<button class="soft" data-act="back">Reading your chats now</button>' : ''}</div><div class="two">${deck()}${week(days)}</div>${books.length ? ready() : ''}`
  },
  rules() {
    const all = S.data.rules, of = v => all.filter(r => r.status === v), rows = of(S.list)
    const none = { on: 'No rules yet. Add one above, or correct your agent and keep the note.', new: 'Nothing is waiting. When you correct your agent, Shade notes it here.', off: 'Nothing is off.' }
    return `<h1>Rules</h1><p class="lead">Your agents get these in every chat they fit.</p>
    <div class="tools"><form class="add" data-form="rule"><input id="rule" autocomplete="off" maxlength="160" placeholder="Add a rule, such as: keep answers short" aria-label="Add a rule"><button class="main">Add</button></form>
    ${pickOne('Which rules', 'list', S.list, [['on', `On ${of('on').length}`], ['new', `Waiting ${of('new').length}`], ['off', `Off ${of('off').length}`]])}</div>
    ${rows.length ? `<ul class="card cards">${rows.map(ruleCard).join('')}</ul>` : `<div class="card"><p class="empty">${none[S.list]}</p></div>`}`
  },
  checks() {
    const { look } = S.data, week = S.data.days.slice(-7), sum = k => week.reduce((n, d) => n + d[k], 0), name = NAME[look.agent] || 'your agent'
    const say = !look.on ? 'Off' : !look.browser ? 'Shade did not find Google Chrome, so it cannot open pages.' : look.failed ? `The last check failed. Check that ${name} is signed in and under its usage limit.` : look.last ? `Last check ${ago(look.last)}.` : 'On. It has not checked a page yet.'
    return `<h1>Page checks</h1><p class="lead near">When your agent finishes a page, Shade opens it and checks it with your rules. Weak work goes back before you see it.</p>
    <div class="card"><div class="line"><span><strong>Check finished pages</strong><small>${say}</small></span>${sw(look.on, 'Check finished pages', 'data-act="look" data-k="on"')}</div>
    ${look.on ? `<div class="line"><span><strong>Check replies and code too</strong><small>It looks for missing parts and claims with no proof. It is wrong more often than the page check.</small></span>${sw(look.text, 'Check replies and code too', 'data-act="look" data-k="text"')}</div>
    <div class="line"><span><strong>Who checks</strong><small>It uses your own account. ${look.used >= look.most ? `All ${look.most} checks for today are used. It starts again tomorrow.` : `Today: ${look.used} of at most ${look.most} checks.`}</small></span>${S.data.agents.length > 1 ? pickOne('Who checks', 'reader', look.agent, S.data.agents.map(a => [a, NAME[a]])) : `<span>${name}</span>`}</div>` : ''}</div>
    ${sum('looks') ? `<div class="card week"><h2>Finished work Shade checked</h2><p class="small">${many(sum('looks'), 'check')} in the last 7 days. ${sum('sent')} sent back to be fixed.</p>${bars(week, d => d.looks)}</div>` : ''}`
  },
  settings() {
    const { hosts, settings: o, version } = S.data
    return `<h1>Settings</h1><div class="card"><h2>Agents</h2>${hosts.filter(h => h.here).map(h => `<div class="line"><span><strong>${h.name}</strong><small>${h.problem ? esc(h.problem) : h.paste ? 'Gets your rules from the line you pasted' : h.part ? 'Partly connected. Turn it on to fix it.' : !h.on ? 'Not connected' : !h.full ? 'Gets your rules in each new chat' : S.speed[h.id] ? `Works. It adds about ${S.speed[h.id]} ms to a message.` : h.seen ? `Gets your rules, and Shade notes your corrections. Last used ${ago(h.seen)}.` : `Connected. Restart ${h.name} and send one message.`}</small></span>${h.on && h.full ? `<button class="soft" data-act="check" data-id="${h.id}">Test it</button>` : ''}${h.paste ? `<button class="soft" data-act="line" data-id="${h.id}">See the line</button>` : ''}${sw(h.on, `Use Shade in ${h.name}`, `data-act="link" data-id="${h.id}"`)}</div>`).join('')}
    <div class="line"><span><strong>Another agent</strong><small>Shade notes corrections and reads past chats in Claude Code and Codex only. Every other agent gets the rules.</small></span><button class="soft" data-act="other">Add it</button></div></div>
    <div class="card"><h2>How Shade works</h2>
    <div class="line"><span><strong>Note my corrections</strong><small>Your agent marks when you correct it, and the note waits on Home.</small></span>${sw(o.hear, 'Note my corrections', 'data-act="set" data-k="hear"')}</div>
    <div class="line"><span><strong>Pause Shade</strong><small>Your agents get no rules until you turn this off.</small></span>${sw(o.paused, 'Pause Shade', 'data-act="set" data-k="paused"')}</div></div>
    <div class="card"><h2>This app</h2><div class="line"><span><strong>Updates</strong><small>You have Shade ${esc(version)}.</small></span><button class="soft" data-act="newest">Look now</button>${pickOne('Updates', 'updates', o.updates, [['on', 'Automatic'], ['ask', 'Ask me'], ['off', 'Off']])}</div>
    <div class="line"><span><strong>Guided start</strong><small>See the first steps again. Nothing is deleted.</small></span><button class="soft" data-act="again">Open it</button></div>
    <p class="small keep">Your rules stay on this computer, in one file in the .shade folder.</p></div>`
  },
}
const HOW = { stop: 'Shade stops the mistake before the file is saved', look: 'Reminds your agent, and checked on finished work', remind: 'Reminds your agent' }
function ruleCard(r) {
  const open = S.open === r.id, where = r.everywhere ? 'In every project' : r.where ? `Only in ${esc(r.where)}` : 'Only in your home folder'
  if (S.fix === r.id) return `<li><textarea aria-label="Change this rule" maxlength="160" rows="3" data-save="fixed">${esc(r.text)}</textarea><div class="acts"><span></span><button class="text" data-act="unfix">Cancel</button><button class="main" data-act="fixed" data-id="${r.id}">Save</button></div></li>`
  const side = r.status === 'new' ? `<button class="soft" data-act="keep" data-id="${r.id}">Keep</button>` : sw(r.status === 'on', 'Use this rule', `data-act="flip" data-id="${r.id}"`)
  return `<li class="${r.status === 'off' ? 'off' : ''}"><div class="line"><button class="words" data-act="more" data-id="${r.id}" aria-expanded="${open}"><strong>${esc(cap(r.text))}</strong><small>${r.status === 'new' || r.said.length || r.count > 1 ? `You said it ${times(r.count)}, last on ${day(r.last)}` : `Added on ${day(r.last)}`}${r.everywhere ? '' : `. ${where}`}${r.status === 'on' && r.how === 'stop' ? '. Stops the mistake' : ''}</small></button>${side}</div>
  ${open ? `<div class="more"><p class="small">${where}. ${HOW[r.how]}.${r.caught ? ` Shade stopped it ${times(r.caught)}.` : ''}${r.again ? ` You had to repeat it ${times(r.again)}.` : ''}</p>${r.said.map(x => `<blockquote>${esc(x)}</blockquote>`).join('')}
  <div class="pair"><button class="text" data-act="fix" data-id="${r.id}">Edit</button>${r.status !== 'off' && !r.everywhere ? `<button class="text" data-act="wide" data-id="${r.id}">Use in every project</button>` : ''}${r.status === 'new' ? `<button class="text" data-act="drop" data-id="${r.id}">Not a rule</button>` : ''}</div></div>` : ''}</li>`
}
function deck() {
  const all = S.data.rules.filter(r => r.status === 'new'), n = all.length, r = all[S.note % (n || 1)]
  const more = unsure().length
  if (!r && more) return `<section class="card deck"><h2 class="say-it">Is Shade right about you?</h2><p>Shade learned ${many(more, 'rule')} from your chats that you have not checked.</p><div class="pair"><button class="main" data-act="show">Check them</button></div></section>`
  if (!r) return `<section class="card deck"><h2 class="say-it">Nothing waits for you</h2><p>When you correct your agent, Shade notes it. You choose here if it becomes a rule.</p><div class="pair"><button class="soft" data-act="tab" data-v="rules">Add a rule yourself</button></div></section>`
  return `<section class="card deck"><h2 class="say-it">${esc(cap(r.text))}</h2><p>You said it ${times(r.count)}${r.where ? ` in ${esc(r.where)}` : ''}, ${ago(r.last)}. Should it be a rule?</p>${r.said[0] ? `<blockquote>${esc(r.said[0])}</blockquote>` : ''}
  <div class="pair"><button class="main" data-act="keep" data-id="${r.id}">Keep it</button><button class="soft" data-act="drop" data-id="${r.id}">Not a rule</button>${n > 1 ? `<button class="text later" data-act="later">Later, ${n - 1} more</button>` : ''}</div></section>`
}
function bars(rows, value) {
  const top = Math.max(5, ...rows.map(value))
  return `<ol class="bars">${rows.map(d => `<li style="--h:${value(d) / top}"><b>${d.messages || value(d) ? value(d) : ''}</b><i class="${d.messages || value(d) ? '' : 'none'}"></i><span>${new Date(d.day + 'T12:00').toLocaleDateString('en-US', { weekday: 'short' })}</span></li>`).join('')}</ol>`
}
function week(days) {
  const rows = days.slice(-7), sum = k => rows.reduce((n, d) => n + d[k], 0), rate = d => d.messages ? Math.round(d.corrections * 100 / d.messages) : 0
  if (!sum('messages')) return '<section class="card week"><h2>Your week</h2><p>Work with your agent for a day. Then you see here if you correct it less.</p></section>'
  return `<section class="card week"><h2>Corrections for each 100 messages</h2><p class="small">${many(sum('corrections'), 'correction')} in ${many(sum('messages'), 'message')} in the last 7 days</p>${bars(rows, rate)}</section>`
}
function ready() {
  const b = S.hit && S.job.trim() ? book(S.hit) : null
  return `<section class="card ready"><div><label for="job">What will you ask your agent next?</label><input id="job" autocomplete="off" maxlength="400" placeholder="Type a job, such as: write a cold email" value="${esc(S.job)}"></div>
  <div aria-live="polite">${b ? `<p><strong>It gets ${b.on ? many(b.points.length, 'rule') : 'no rules'} for ${esc(low(b.kind))}${b.on ? '' : ', because that playbook is off'}</strong></p><button class="soft" data-act="read" data-id="${b.id}">Read them</button>` : `<p class="small">${S.job.trim() && S.hit === false ? 'No playbook fits this. Your agent still gets the rules that are on.' : 'You see here which of your rules it gets before it starts.'}</p>`}</div></section>`
}
const noBooks = () => `<section class="page"><h1>Playbooks</h1><p class="lead">A playbook holds how you like one kind of work, such as cold emails. Shade writes them from your past chats, and your agent gets the right one before it starts.</p>
  ${S.data.job.status === 'running' ? '<button class="main" data-act="back">Reading your chats now</button>' : S.data.agents.length ? `${S.data.agents.length > 1 ? pickOne('Which agent reads your chats', 'agent', S.agent, S.data.agents.map(a => [a, NAME[a]])) : ''}<p><button class="main" data-act="study">Read my chats</button></p><p class="lead">Parts of your messages go to your own ${NAME[S.agent]}. It takes a few minutes.</p>` : '<p class="lead">Shade needs Claude Code or Codex on this computer.</p>'}</section>`
function sides() {
  const run = testing(), b = run && !S.data.books.some(x => x.proof?.plain) ? book(run) : book(), p = b.proof
  const top = `<div class="top"><button class="pick" data-act="menu">${esc(cap(b.kind))}${arrow}</button>${run === b.id ? '' : `<p class="small">${NAME[S.agent]} did one small job twice, so you can see what your rules change.</p>`}</div>`
  if (run === b.id) return `<section class="home one">${top}<div class="sides"><div class="side no"><h2>Without Shade</h2><p>${NAME[S.agent]} is doing one small job with no rules</p></div><div class="side yes"><h2>With Shade</h2><p>Then the same job with your ${many(b.points.length, 'rule')}</p></div></div><div class="foot"><p class="rule">This takes a minute or two. You can leave this page.</p></div></section>`
  if (!p?.plain) return `<section class="home one"><div class="sides choose"><div class="side no"><h1>See what Shade changes</h1><p>Pick a kind of work. ${NAME[S.agent]} does one small job twice, without your rules and then with them.</p><p class="small">Each one uses 4 calls to your ${NAME[S.agent]} account.</p></div><div class="side yes"><nav class="kinds" data-keep="choose" aria-label="Kinds of work">${S.data.books.filter(x => x.points.length).map(x => `<button data-act="test" data-id="${x.id}" ${run ? 'disabled' : ''}>${esc(cap(x.kind))}</button>`).join('')}</nav></div></div></section>`
  const yes = S.side === 'yes', f = p.fixes?.[S.at % (p.fixes.length || 1)]
  if (S.full || !f) {
    const say = p.after < p.before ? `Without Shade, ${p.before} of your rules were missed. With Shade, ${p.after}.` : p.after > p.before ? 'Your rules made this one worse, so Shade turned them off.' : p.before ? 'No difference this time. Both missed the same number of your rules.' : 'No difference this time. Both followed your rules.'
    return `<section class="home full">${top}<div class="seg which" role="radiogroup" aria-label="Version"><button role="radio" aria-checked="${!yes}" data-act="side" data-v="no">Without Shade</button><button role="radio" aria-checked="${yes}" data-act="side" data-v="yes">With Shade</button></div>
    <div class="sides ${yes ? 'showyes' : ''}"><div class="side no"><h2>Without Shade</h2><div class="work" tabindex="0" data-keep="no">${prose(p.plain)}</div></div><div class="side yes"><h2>With Shade</h2><div class="work" tabindex="0" data-keep="yes">${prose(p.guided)}</div></div></div>
    <div class="foot"><p class="rule">${say}</p>${f ? '<button class="main" data-act="full">Back</button>' : `<button class="text" data-act="test" data-id="${b.id}" ${run ? 'disabled' : ''}>Test again</button>`}</div></section>`
  }
  const n = p.fixes.length, count = n > 1 ? `<p class="small count">Example ${S.at % n + 1} of ${n}</p>` : ''
  return `<section class="home one">${top}<div class="sides"><div class="side no"><h2>Without Shade, it wrote</h2><p>${esc(f.old)}</p></div><div class="side yes"><h2>With Shade, it wrote</h2><p>${esc(f.new)}</p></div></div>
  <div class="foot"><div class="rule"><h2>The rule that changed it</h2><p>${esc(f.do)}</p></div>${count}<button class="text" data-act="full">Read both in full</button>${n > 1 ? '<button class="main" data-act="step">Next example</button>' : S.data.books.length > 1 ? '<button class="main" data-act="menu">Other kinds of work</button>' : ''}</div></section>`
}
function books(b) {
  const busy = testing()
  return `<section class="books"><aside class="panel"><h2>Playbooks</h2>
  <nav class="kinds" data-keep="kinds" aria-label="Kinds of work">${S.data.books.map(x => `<button data-act="open" data-id="${x.id}" ${x === b ? 'aria-current="true"' : ''}>${esc(cap(x.kind))}${x.on ? '' : '<span>Off</span>'}</button>`).join('')}</nav>
  ${S.data.job.status === 'running' ? '<button class="soft" data-act="back">Reading your chats now</button>' : '<button class="soft" data-act="study">Read my newest chats</button>'}</aside>
  <div class="rules panel" data-keep="rules"><div class="hd"><h1>${esc(cap(b.kind))}</h1><button class="switch" role="switch" aria-checked="${b.on}" aria-label="Give these rules to my agent" data-act="switch" data-id="${b.id}"><i></i></button></div>
  <p>${b.on ? 'Your agent gets these rules before it starts.' : 'This is off, so your agent does not get these rules.'}</p><div class="pair"><button class="text phone" data-act="menu">Other kinds of work</button>${b.points.length ? `<button class="soft" data-act="${b.proof?.plain ? 'see' : 'test'}" data-id="${b.id}" ${busy && !b.proof?.plain ? 'disabled' : ''}>${busy === b.id ? 'Testing now' : b.proof?.plain ? 'See your agent with and without it' : 'Test it on one job, 4 calls'}</button>` : ''}</div>
  <ol class="points ${b.on ? '' : 'off'}">${b.points.map((p, i) => `<li>${S.edit === i ? `<div class="editor"><textarea aria-label="Change this rule" maxlength="180" rows="3">${esc(p.do)}</textarea><div class="acts"><button class="text" data-act="remove" data-i="${i}">Remove</button><span></span><button class="text" data-act="cancel">Cancel</button><button class="main" data-act="save">Save</button></div></div>`
    : `<details name="rule"><summary>${esc(p.do)}</summary><p class="small">You said this ${times(p.times)}${p.said[0] ? `, last on ${day(p.said[0].ts)}` : ''}</p>${p.said.slice(0, 2).map(q => `<blockquote>${esc(q.text.replace(/\s+\.\.\.\s+/g, ' … '))}</blockquote>`).join('')}<button class="text" data-act="edit" data-i="${i}">Edit this rule</button></details>`}</li>`).join('')}</ol>${b.points.length ? '' : '<p>No rules are left here. Read your newest chats to find more.</p>'}</div></section>`
}
function prose(text) {
  const plain = esc(text).replace(/\*\*(.+?)\*\*/g, '$1').replace(/(^|\s)\*(\S.*?)\*(?=\s|$)/gm, '$1$2')
  return plain.split(/(```[\s\S]*?(?:```|$))/).map(part => part.startsWith('```') ? `<pre>${part.replace(/^```\w*\n?|```$/g, '').trimEnd()}</pre>` :
    part.split(/\n{2,}/).map(p => p.trim()).filter(p => p && !/^-{3,}$/.test(p)).map(p => {
      const [first, ...rest] = p.split('\n'), head = /^#+ /.test(first), body = (head ? rest : [first, ...rest]).join('\n')
      return (head ? `<h3>${first.replace(/^#+ /, '')}</h3>` : '') + (body ? `<p>${body.replace(/^[-*] /gm, '• ').replace(/ *\n/g, '<br>')}</p>` : '')
    }).join('')).join('')
}

// Draw a screen and keep the keyboard, the scroll and an open rule where they were.
let shown
function render() {
  const a = document.activeElement, d = a?.dataset, id = a?.id, caret = a?.selectionStart
  const again = id ? '#' + id : d?.act && ['act', 'id', 'i', 'v'].map(k => d[k] == null ? '' : `[data-${k}="${d[k]}"]`).join('')
  const pos = $$('[data-keep]').map(e => [e.dataset.keep, e.scrollTop]), open = $('details[open] summary')?.textContent, now = view()
  $('#app').innerHTML = screens[now]()
  if (now !== shown) { $('#app').classList.toggle('enter', !shown); shown = now } else $('#app').classList.remove('enter')
  pos.forEach(([k, y]) => { const e = $(`[data-keep="${k}"]`); if (e) e.scrollTop = y })
  if (open) { const e = $$('summary').find(s => s.textContent === open); if (e) e.parentNode.open = true }
  if (again) { const e = $(again); e?.focus({ preventScroll: true }); if (id === 'job') e?.setSelectionRange(caret, caret) }
  place()
}
let undo
const hush = () => { $('#toast').className = '' }
function toast(text, back) {
  const e = $('#toast'); undo = back
  e.innerHTML = `<span>${esc(text)}</span>${back ? '<button data-act="undo">Undo</button>' : ''}`; e.classList.add('on')
  clearTimeout(toast.t); toast.t = setTimeout(() => e.classList.remove('on'), 8000)
}

// Buttons

async function welcomed() {
  S.again = false; S.step = 0
  if (!S.data.welcomed) return run({ act: 'set', welcomed: true })
  render()
}
const act = {
  agent: d => { S.agent = d.v; render() },
  study: () => { S.away = false; S.learned = false; return run({ act: 'study', agent: S.agent }) },
  stop: async () => { if (await run({ act: 'stop' })) toast('Stopped. Your playbooks did not change.') },
  away: () => { S.away = true; S.tab = 'home'; if (!S.data.welcomed) return welcomed(); render() },
  back: () => { S.away = false; render() },
  go: () => { hush(); S.learned = S.words = false; S.queue = null; S.at = 0; S.tab = 'home'; return welcomed() },
  next: () => { hush(); S.step++; render(); $('#first')?.focus() },
  prev: () => { S.step--; render() },
  show: () => { S.learned = true; S.queue = null; S.at = 0; render() },
  may: d => { allowed()[d.k] = !S.may[d.k]; render() },
  pick: () => { if (!S.data.hosts.some(h => h.here)) return act.other(); S.may = { ...allowed(), link: false }; S.chose = S.pick = true; render() },
  picked: () => { hush(); S.pick = false; render() },
  allow: async () => {
    const { read, link, hear } = allowed(), b = $('.main'); b.disabled = true; b.textContent = 'One moment'
    try {
      const out = await call({ act: 'allow', read, link, hear, agent: S.agent }); take(out.state)
      if (out.failed.length) toast(out.failed[0])
      if (read) S.step = 2; else if (unsure().length) return act.show(); else S.step = 3
      render(); soon()
    } catch (error) { render(); toast(error.message) }
  },
  yes: async () => {
    const c = S.queue[S.at], was = c.do, now = S.words ? $('textarea').value.trim().replace(/\s+/g, ' ') : was
    try {
      if (now !== was) await call({ act: 'edit', id: c.book, was, do: now })
      const out = await call({ act: 'sure', id: c.book, was: now, on: true })
      c.do = now; c.said = 'yes'; S.words = false; S.at++; take(out.state); render()
      toast('Kept', () => run({ act: 'sure', id: c.book, was: now, on: false }).then(() => act.unsay(c)))
    } catch (error) { toast(error.message) }
  },
  no: async () => {
    const c = S.queue[S.at]; try { const out = await call({ act: 'remove', id: c.book, was: c.do }); c.said = 'no'; S.at++; take(out.state); render() } catch (error) { return toast(error.message) }
    toast('Removed. Shade will not learn it again.', () => run({ act: 'restore', id: c.book }).then(() => act.unsay(c)))
  },
  unsay: c => { c.said = ''; if (S.queue?.includes(c)) S.at = S.queue.indexOf(c); render() },
  word: () => { S.words = true; render(); const e = $('textarea'); e.focus(); e.setSelectionRange(e.value.length, e.value.length) },
  unword: () => { S.words = false; render() },
  enough: () => { hush(); S.at = S.queue.length; render() },
  other: () => { hush(); S.other = ''; S.copied = false; render(); $('#named').focus() },
  shut: () => { S.other = null; render() },
  named: async d => {
    const e = $('#named'), name = d?.v || e.value; if (!name.trim()) return e.focus()
    try { const out = await call({ act: 'named', name }); S.other = out.id.startsWith('mine:') ? out.id : null; take(out.state); render(); if (S.other == null) toast(`${NAME[out.id]} gets your rules in its next chat.`) } catch (error) { toast(error.message) }
  },
  line: d => { S.other = d.id; S.copied = false; render() },
  copy: async () => {
    const e = $('#paste'), all = document.createRange(); all.selectNodeContents(e); getSelection().removeAllRanges(); getSelection().addRange(all)
    try { await navigator.clipboard.writeText(e.textContent); S.copied = true } catch { S.copied = document.execCommand('copy') }
    S.copied ? render() : toast('Press Command and C to copy the marked line')
  },
  again: () => { S.again = true; S.step = 0; render() },
  idea: d => { $('#first').value = d.v; $('#first').focus() },
  first: async () => { const text = $('#first').value; if (!text.trim()) return $('#first').focus(); if (await run({ act: 'rule-add', text })) act.go() },
  add: async () => { const e = $('#rule'), text = e.value; if (!text.trim()) return e.focus(); if (await run({ act: 'rule-add', text })) { S.list = 'on'; render(); toast('Rule added. Your agents get it from the next message.'); $('#rule').value = ''; $('#rule').focus() } },
  list: d => { S.list = d.v; S.open = S.fix = null; render() },
  more: d => { S.open = S.open === d.id ? null : d.id; render() },
  later: () => { S.note++; render() },
  keep: async d => { if (await run({ act: 'rule', id: d.id, to: 'on' })) toast('Kept. Your agents get it from the next message.', () => run({ act: 'rule', id: d.id, to: 'new' })) },
  drop: async d => { if (await run({ act: 'rule', id: d.id, to: 'off' })) toast('Not a rule. It stays off.', () => run({ act: 'rule', id: d.id, to: 'new' })) },
  flip: async d => { const on = S.data.rules.find(r => r.id === d.id).status === 'on'; if (await run({ act: 'rule', id: d.id, to: on ? 'off' : 'on' })) toast(on ? 'Rule off' : 'Rule on', () => run({ act: 'rule', id: d.id, to: on ? 'on' : 'off' })) },
  wide: async d => { if (await run({ act: 'rule', id: d.id, to: 'on', everywhere: true })) { S.list = 'on'; render(); toast('On in every project') } },
  fix: d => { S.fix = d.id; render(); const e = $('textarea'); e.focus(); e.setSelectionRange(e.value.length, e.value.length) },
  unfix: () => { S.fix = null; render() },
  fixed: async () => { const id = S.fix, text = $('textarea').value; try { const out = await call({ act: 'rule', id, text }); S.fix = null; take(out.state); render(); toast('Saved') } catch (error) { toast(error.message) } },
  link: async d => { const h = S.data.hosts.find(x => x.id === d.id), on = !h.on; if (await run({ act: 'link', agent: d.id, on })) { delete S.speed[d.id]; render(); if (S.data.welcomed) toast(!on ? `${h.name} is not connected now. Your rules stay.` : h.full ? `Connected. Restart ${h.name}, and allow the Shade hooks if it asks.` : `${h.name} gets your rules in its next chat.`) } },
  check: async d => { toast(`Testing ${NAME[d.id]}`); const out = await run({ act: 'check', agent: d.id }); if (out) { S.speed[d.id] = out.ms; render(); toast(`Shade works in ${NAME[d.id]}`) } },
  look: d => run({ act: 'look', [d.k]: !S.data.look[d.k] }),
  reader: d => run({ act: 'look', on: true, agent: d.v }),
  set: d => run({ act: 'set', [d.k]: !S.data.settings[d.k] }),
  updates: d => run({ act: 'set', updates: d.v }),
  newest: async () => { toast('Looking for a new version'); const out = await run({ act: 'newest' }); if (out) toast(out.newest ? 'You have the newest Shade' : `Shade is updating to ${out.version}. Open it again in a minute.`) },
  tab: d => { hush(); S.tab = d.v; S.edit = S.fix = S.open = null; S.full = false; render() },
  read: d => { S.tab = 'books'; act.open(d) },
  open: d => { hush(); S.sel = d.id; S.edit = null; S.at = 0; S.full = false; S.job = ''; S.hit = null; $('#menu').close(); render(); const r = $('.rules'); if (r) r.scrollTop = 0 },
  see: d => { S.tab = 'sides'; act.open(d) },
  test: async d => { $('#menu').close(); S.sel = d.id; S.tab = 'sides'; S.full = false; S.at = 0; await run({ act: 'test', id: d.id }) },
  step: () => { S.at = (S.at + 1) % book().proof.fixes.length; render() },
  full: () => { S.full = !S.full; render() },
  side: d => { S.side = d.v; render() },
  switch: async () => { const b = book(); if (await run({ act: 'switch', id: b.id, on: !b.on })) toast(b.on ? `${cap(b.kind)} is off` : `${cap(b.kind)} is on`) },
  edit: d => { S.edit = +d.i; render(); const t = $('textarea'); t.focus(); t.setSelectionRange(t.value.length, t.value.length) },
  cancel: () => { S.edit = null; render() },
  save: async () => {
    const id = S.sel, was = book().points[S.edit].do, now = $('textarea').value.trim().replace(/\s+/g, ' ')
    if (now === was) return act.cancel()
    try { const out = await call({ act: 'edit', id, was, do: now }); S.edit = null; take(out.state); render(); toast('Saved', () => run({ act: 'edit', id, was: now, do: was })) } catch (error) { toast(error.message) }
  },
  remove: async d => { const id = S.sel, was = book().points[+d.i].do; S.edit = null; if (await run({ act: 'remove', id, was })) toast('Rule removed', () => run({ act: 'restore', id })) },
  undo: () => { $('#toast').classList.remove('on'); const back = undo; undo = null; back?.() },
  menu: () => {
    const m = $('#menu'), row = (b, go, more = '') => `<li><button data-act="${go}" data-id="${b.id}">${esc(cap(b.kind))}<span>${more}</span></button></li>`, all = S.data.books
    if (S.tab === 'books') m.innerHTML = `<h2>Kinds of work</h2><ul>${all.map(b => row(b, 'open', b.on ? '' : 'Off')).join('')}</ul>`
    else {
      const done = all.filter(b => b.proof?.plain), rest = all.filter(b => !b.proof?.plain && b.points.length)
      m.innerHTML = (done.length ? `<h2>Done both ways</h2><ul>${done.map(b => row(b, 'open')).join('')}</ul>` : '') + (rest.length && !testing() ? `<h2>Try another</h2><p>Each one uses 4 calls to your ${NAME[S.agent]} account.</p><ul>${rest.map(b => row(b, 'test')).join('')}</ul>` : '')
    }
    m.showModal()
  },
}
document.addEventListener('click', e => { const b = e.target.closest('[data-act]'); if (b && !b.disabled) act[b.dataset.act]?.(b.dataset); if (e.target.id === 'menu') e.target.close() })
document.addEventListener('keydown', e => {
  if (!e.target.matches('textarea')) return
  const mine = e.target.dataset.save
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); mine === 'yes' ? act.yes() : mine ? act.fixed() : act.save() }
  if (e.key === 'Escape') mine === 'yes' ? act.unword() : mine ? act.unfix() : act.cancel()
})
document.addEventListener('submit', e => { e.preventDefault(); ({ first: act.first, named: act.named })[e.target.dataset.form]?.() ?? (e.target.dataset.form === 'rule' && act.add()) })
let typing
document.addEventListener('input', e => {
  if (e.target.id !== 'job') return
  S.job = e.target.value; clearTimeout(typing)
  typing = setTimeout(async () => {
    const text = S.job; let ids = []
    if (text.trim()) try { ids = (await call({ act: 'match', text })).ids } catch (error) { return toast(error.message) }
    if (text !== S.job) return
    S.hit = text.trim() ? ids[0] || false : null; if (ids[0]) { S.sel = ids[0]; S.edit = null } render()
    if (ids[0]) $('aside [aria-current]')?.scrollIntoView({ block: 'nearest' })
  }, 180)
})

// One eclipse carries the app. It opens Shade, turns while Shade reads, then becomes the edge between the two versions.
// The light is worked out on a small grid and enlarged, so it has no lines or steps.

const cv = $('#sky'), g = cv.getContext('2d'), soft = document.createElement('canvas'), sg = soft.getContext('2d'), grain = document.createElement('canvas')
grain.width = grain.height = 256
{ const q = grain.getContext('2d'), d = q.createImageData(256, 256); for (let i = 0; i < d.data.length; i += 4) { d.data[i] = d.data[i + 1] = d.data[i + 2] = Math.random() * 255; d.data[i + 3] = 5 } q.putImageData(d, 0, 0) }
const CELL = 7
let W, H, D, pixels, frame = 0, last = 0, first = true, point = null
const now = { x: 0, y: 0, r: 1, lit: 1, bead: -.8, cover: 1 }, goal = {} // Where the moon is, and where it goes.
let opened = 0
function size() { D = Math.min(2, devicePixelRatio || 1); W = innerWidth; H = innerHeight; cv.width = W * D; cv.height = H * D; soft.width = Math.ceil(W / CELL) + 1; soft.height = Math.ceil(H / CELL) + 1; pixels = sg.createImageData(soft.width, soft.height); place(true) }
function light(t) {
  const { x, y, r, lit, cover } = now, p = pixels.data, w = soft.width, wide = Math.max(W, H), a = lit * (.35 + .65 * cover), one = t * .00011, two = t * .00007
  for (let j = 0, i = 0; j < soft.height; j++) for (let k = 0; k < w; k++, i += 4) {
    const u = k * CELL - x, v = j * CELL - y, s = Math.sqrt(u * u + v * v) || 1, d = Math.max(0, s - r) / wide, c = u / s, n = v / s, c2 = c * c - n * n, n2 = 2 * c * n
    // Wide, slow petals like a real corona, from the angle alone.
    const petal = .5 + .3 * (c2 * Math.cos(one) + n2 * Math.sin(one)) + .16 * (c * c2 - n * n2) * Math.cos(two * 3) + .14 * (n * c2 + c * n2) * Math.sin(two * 2 + 1) + .1 * (c2 * c2 - n2 * n2) * Math.cos(one * 2 + 2)
    const near = Math.exp(-d / (.016 + .1 * Math.max(0, petal))) * a, far = Math.exp(-d / .3) * (.35 + .5 * petal)
    p[i] = 10 + near * 172 + far * 58; p[i + 1] = 6 + near * 84 + far * 24; p[i + 2] = 16 + near * 38 + far * 42; p[i + 3] = 255
  }
  sg.putImageData(pixels, 0, 0)
}
function glow(x, y, r0, r1, rgb, a, power) {
  const q = g.createRadialGradient(x, y, r0, x, y, r1); for (let i = 0; i <= 16; i++) q.addColorStop(i / 16, `rgba(${rgb},${a * (1 - i / 16) ** power})`)
  g.fillStyle = q; g.fillRect(x - r1, y - r1, r1 * 2, r1 * 2)
}
function sky(t) {
  const { x, y, r, lit, bead, cover } = now, open = 1 - cover, bx = x + Math.cos(bead) * r, by = y + Math.sin(bead) * r
  light(t); g.setTransform(D, 0, 0, D, 0, 0); g.globalCompositeOperation = 'source-over'; g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high'
  g.drawImage(soft, -CELL / 2, -CELL / 2, soft.width * CELL, soft.height * CELL)
  g.globalCompositeOperation = 'lighter'; glow(x, y, r, r + 80, '255,190,134', .5 * lit, 3.2)
  if (open > .002) { // The sun, before the moon has covered it.
    g.globalCompositeOperation = 'source-over'; const q = g.createRadialGradient(x, y, 0, x, y, r); q.addColorStop(0, '#fff3e2'); q.addColorStop(.7, '#ffd9b4'); q.addColorStop(1, '#ffab7d')
    g.fillStyle = q; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill()
  } else glow(bx, by, 0, 230, '255,182,140', .42 * lit, 3)
  g.globalCompositeOperation = 'source-over'; g.fillStyle = '#0a0610'; g.beginPath(); g.arc(x + open * r * 1.7, y - open * r * 1.15, r + .5, 0, 7); g.fill()
  if (open < .002) {
    g.strokeStyle = 'rgba(255,244,230,.92)'; g.lineWidth = 1.5; g.beginPath(); g.arc(x, y, r, 0, 7); g.stroke()
    g.globalCompositeOperation = 'lighter'; glow(bx, by, 0, 90, '255,206,160', .45 * lit, 3.4); glow(bx, by, 0, 15, '255,248,236', 1.6, 1.3)
  }
  g.globalCompositeOperation = 'source-over'; g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = g.createPattern(grain, 'repeat'); g.fillRect(0, 0, cv.width, cv.height)
}
const turn = (from, to) => Math.atan2(Math.sin(to - from), Math.cos(to - from))
function move(t) {
  frame = 0
  const alive = !still && shown !== 'home', step = Math.min(50, t - last || 16)
  if (alive && t - last < 30 && now.cover === 1) return wake() // About 30 frames a second is enough for slow light.
  last = t
  const k = still ? 1 : 1 - Math.exp(-step / 130); let left = 0
  for (const n of ['x', 'y', 'r', 'lit']) { const d = goal[n] - now[n]; now[n] += d * k; left += Math.abs(d) * (n === 'lit' ? 300 : 1) }
  const to = shown !== 'learned' || !point ? goal.bead : Math.atan2(point[1] - now.y, point[0] - now.x), b = turn(now.bead, shown === 'study' ? now.bead + step * .0011 : to)
  now.bead += shown === 'study' ? b : b * k * .5; if (shown === 'home') left += Math.abs(b) * 300
  if (now.cover < 1) { const q = Math.min(1, Math.max(0, t - opened) / 2100); now.cover = q === 1 ? 1 : 1 - (1 - q) ** 3 * (1 + 2.2 * q); if (1 - now.cover < .002) now.cover = 1 }
  sky(t); if (alive || left > .6 || now.cover < 1) wake()
}
const wake = () => { if (!frame && !document.hidden) frame = requestAnimationFrame(move) }
function place(jump) {
  if (!W) return
  const small = W < 761, home = shown === 'home', two = home && S.tab === 'sides'
  goal.lit = home && small ? .3 : 1; goal.bead = -.8
  if (shown === 'other') goal.bead = -2.6
  if (shown === 'start') goal.bead = [-.8, -2.3, -.95, .55][S.step] // The light moves around the moon with each step.
  if (!home) Object.assign(goal, { r: small ? Math.max(W * .66, 236) : Math.min(W, H) * .415, x: W / 2, y: H / 2 })
  else if (two && !small) Object.assign(goal, { r: H * 1.5, x: W / 2 - H * 1.5 + 2, y: H / 2, bead: Math.asin(-.04 / 1.5) })
  else if (two) Object.assign(goal, { r: H * 5, x: W / 2, y: (document.documentElement.classList.contains('mac') ? 82 : 62) - H * 5, bead: Math.PI / 2 - W * .32 / (H * 5) }) // Under the header, so it crosses no words.
  else Object.assign(goal, small ? { r: W * .6, x: W * .78, y: H * .5, lit: .6 } : { r: H * .46, x: Math.max(W * .8, W - H * .33), y: H * .57, lit: .85 }, { bead: { home: -2.2, rules: -2.6, books: -3, checks: 2.9, settings: 2.5 }[S.tab] }) // Behind the glass, clear of the titles.
  if (first && shown) { now.cover = still || shown !== 'start' ? 1 : 0; opened = performance.now(); first = false; jump = true }
  if (jump || still) Object.assign(now, goal)
  wake()
}
addEventListener('pointermove', e => { if (e.pointerType === 'mouse') { point = [e.clientX, e.clientY]; if (shown !== 'home') wake() } })
addEventListener('resize', size); document.addEventListener('visibilitychange', wake)
size(); refresh()
