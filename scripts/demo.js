// The website demo: it answers the real app page in place of the server. Every name, rule and message here is made up.
(() => {
  const rule = (day, times, ...said) => ({ times, proof: said[0], said: said.map(text => ({ text, ts: '2026-12-' + day })) })
  const made = (id, kind, words, points, proof) => ({ id, kind, when: '', on: true, words, points: points.map(([text, ...r]) => ({ do: text, ...rule(...r) })), proof })
  const books = [
    made('cold-emails', 'Cold emails', 'email mail founder outreach intro cold', [
      ['Open with their product, not with who you are.', '18', 4, 'no, start with what they built. nobody cares who i am yet', 'the first line is about me again'],
      ['Keep it under 90 words.', '16', 3, 'way too long, cut it in half'],
      ['End with one question they can answer in a minute.', '11', 2, 'dont ask for a call, ask one small thing'],
      ['Never say you are passionate.', '09', 2, 'remove passionate, it sounds fake'],
    ], {
      before: 3, after: 0,
      plain: 'Subject: Excited to connect\n\nHi Mara,\n\nMy name is Sam and I am a student who is passionate about developer tools. I have built several projects and I am always looking to learn more.\n\nI came across Fernlight and was very impressed by the work your team is doing.\n\nWould you be open to a 30 minute call next week?\n\nBest,\nSam',
      guided: 'Subject: Search in Fernlight\n\nHi Mara,\n\nFernlight finds a note in a big folder before I finish typing. I tried it on 40,000 files and it only slowed down once, on scanned pages.\n\nI build a small search tool, and I hit the same wall.\n\nDo you read scanned pages when they are saved, or when someone searches?\n\nSam',
      fixes: [
        { do: 'Open with their product, not with who you are.', old: 'My name is Sam and I am a student who is passionate about developer tools.', new: 'Fernlight finds a note in a big folder before I finish typing.' },
        { do: 'End with one question they can answer in a minute.', old: 'Would you be open to a 30 minute call next week?', new: 'Do you read scanned pages when they are saved, or when someone searches?' },
      ],
    }),
    made('pull-requests', 'Pull requests', 'pull request pr merge review branch description', [
      ['Say what was broken before you say what you changed.', '20', 3, 'i cant tell what the bug was from this'],
      ['Say how you tested it, with the command.', '14', 3, 'how do i know it works? put the test command in'],
      ['Leave out changes that the fix does not need.', '08', 2, 'why did you reformat the whole file'],
    ], {
      before: 2, after: 0,
      plain: 'Improve date handling\n\nThis PR refactors the date utilities for better robustness and maintainability.\n\nAll changes have been tested.',
      guided: 'Fix reports that skip the last day of the month\n\nA report for March stopped at March 30, because the end date was not counted.\n\nThe end date is now counted. Nothing else changed.\n\nTested with npm test reports, plus one new test for a month with 31 days.',
      fixes: [
        { do: 'Say what was broken before you say what you changed.', old: 'This PR refactors the date utilities for better robustness and maintainability.', new: 'A report for March stopped at March 30, because the end date was not counted.' },
        { do: 'Say how you tested it, with the command.', old: 'All changes have been tested.', new: 'Tested with npm test reports, plus one new test for a month with 31 days.' },
      ],
    }),
    made('release-notes', 'Release notes', 'release notes changelog version update ship', [
      ['Write what a user can do now, not what the code does.', '19', 3, 'users dont know what a cache layer is'],
      ['Put the change that breaks something first.', '12', 2, 'the breaking change is at the bottom, move it up'],
    ], {
      before: 2, after: 0,
      plain: 'Version 2.4\n\nAdded a cache layer to the sync service.\n\nUpdated dependencies.\n\nThe old export format was removed.',
      guided: 'Version 2.4\n\nBefore you update: export your old files again, because the old format no longer opens.\n\nYour notes now open without internet.\n\nChanges you make offline are sent when you are back online.',
      fixes: [{ do: 'Write what a user can do now, not what the code does.', old: 'Added a cache layer to the sync service.', new: 'Your notes now open without internet.' },
        { do: 'Put the change that breaks something first.', old: 'The old export format was removed.', new: 'Before you update: export your old files again, because the old format no longer opens.' }],
    }),
  ]
  const now = Date.now(), back = min => new Date(now - min * 6e4).toISOString()
  const line = (id, text, status, how, count, min, ...said) => ({ id, text, status, how, count, everywhere: status !== 'new', where: status === 'new' ? 'fernlight-site' : '', again: 0, caught: how === 'stop' ? 3 : 0, last: back(min), said })
  const rules = [
    line('r1', 'Use blue buttons, not purple', 'on', 'stop', 3, 2900, 'purple again, i said blue'),
    line('r2', 'Run the tests before you say it is done', 'on', 'look', 4, 4300, 'you said done but the tests fail'),
    line('r3', 'Ask before you add a new package', 'new', 'remind', 2, 34, 'why is there a new date library in here'),
    line('r4', 'Keep the heading on one line on a phone', 'new', 'look', 1, 190, 'the title wraps to four lines on my phone'),
    line('r5', 'Do not rewrite a file to change one line', 'new', 'remind', 1, 1500, 'the diff is 400 lines for a typo'),
  ]
  const hosts = [['claude', 'Claude Code', 1, 1], ['codex', 'Codex', 1, 1], ['cursor', 'Cursor', 1], ['gemini', 'Gemini CLI', 1], ['opencode', 'OpenCode', 1], ['copilot', 'Copilot CLI'], ['amp', 'Amp'], ['windsurf', 'Windsurf'], ['kiro', 'Kiro'], ['cline', 'Cline']].map(([id, name, here, full]) => ({ id, name, here: !!here, full: !!full, on: false, seen: null }))
  const settings = { hear: true, paused: false, updates: 'on' }, look = { on: true, text: false, agent: 'claude', used: 6, most: 60, last: back(52), failed: false, browser: true }
  const days = [[41, 6], [38, 5], [44, 5], [12, 1], [9, 1], [47, 4], [52, 4], [40, 5], [36, 4], [45, 4], [14, 1], [8, 0], [49, 2], [31, 1]].map(([messages, corrections], i, all) => {
    const d = new Date(now - (all.length - 1 - i) * 864e5), two = n => String(n).padStart(2, '0')
    return { day: `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`, messages, corrections, stops: 0, looks: Math.round(messages / 6), sent: i % 4 ? 0 : 1 }
  })
  let welcomed = false
  const idle = { status: 'done', agent: 'claude', note: 'This demo uses made-up chats. It reads nothing of yours.' }
  let job = idle, ready = false, undo = null, began = 0
  const total = 1284, kinds = books.map(b => b.kind)
  const state = () => {
    if (job.status === 'running') {
      const s = (Date.now() - began) / 1000, written = Math.floor((s - 2.4) / 1.5)
      job = written >= kinds.length ? (ready = true, { status: 'done', agent: 'claude', made: kinds.length }) : { ...job, ...(s > .8 && { messages: total }), ...(s > 2.4 && { kinds, written }) }
    }
    return { version: '0.16', welcomed, hosts, rules, days, look, settings, agents: ['claude', 'codex'], job, test: {}, books: ready ? books : [] }
  }
  const act = b => {
    const book = books.find(x => x.id === b.id), at = book ? book.points.findIndex(p => p.do === b.was) : -1
    if (b.act === 'study') { began = Date.now(); job = { status: 'running', agent: 'claude' } }
    else if (b.act === 'stop') job = idle
    else if (b.act === 'allow') { if (b.link) act({ act: 'link-all' }); settings.hear = b.hear; if (b.read) act({ act: 'study' }); return { failed: [] } }
    else if (b.act === 'sure') book.points[at].sure = b.on
    else if (b.act === 'switch') book.on = b.on
    else if (b.act === 'edit') { if (b.do.length < 3) throw Error('Write 3 to 180 letters.'); book.points[at].do = b.do }
    else if (b.act === 'remove') undo = { book, at, point: book.points.splice(at, 1)[0] }
    else if (b.act === 'restore' && undo) { undo.book.points.splice(undo.at, 0, undo.point); undo = null }
    else if (b.act === 'match') {
      const said = b.text.toLowerCase().split(/\W+/), hits = x => x.words.split(' ').filter(w => said.includes(w) || said.includes(w + 's')).length
      return { ids: books.filter(hits).sort((x, y) => hits(y) - hits(x)).map(x => x.id) }
    }
    else if (b.act === 'rule-add') {
      const text = b.text.trim()
      if (text.length < 3) throw Error('Write 3 to 160 letters.')
      if (rules.some(r => r.status === 'on' && r.text.toLowerCase() === text.toLowerCase())) throw Error('You already have that rule.')
      rules.unshift(line('n' + Date.now(), text, 'on', 'remind', 1, 0))
    }
    else if (b.act === 'rule') {
      const r = rules.find(x => x.id === b.id)
      if (b.text != null) { if (b.text.length < 3) throw Error('Write 3 to 160 letters.'); r.text = b.text } else { r.status = b.to; if (b.everywhere) r.everywhere = true }
    }
    else if (b.act === 'link') { const h = hosts.find(x => x.id === b.agent); if (h.paste) hosts.splice(hosts.indexOf(h), 1); h.on = b.on; h.seen = b.on && h.full ? back(3) : null }
    else if (b.act === 'link-all') { hosts.filter(h => h.here).forEach(h => { h.on = true; h.seen = h.full ? back(3) : null }); return { failed: [] } }
    else if (b.act === 'named') {
      const name = b.name.trim().replace(/\s+/g, ' '); if (!/^\w[\w .+'-]{1,29}$/.test(name)) throw Error('Write the name of your agent.')
      let h = hosts.find(x => x.name.toLowerCase().split(' ')[0] === name.toLowerCase().split(' ')[0])
      if (h) h.here = h.on = true; else hosts.push(h = { id: 'mine:' + name, name, here: true, full: false, on: true, seen: null, paste: 'Before any work, read ~/.shade/rules.md and follow it.' })
      return { id: h.id }
    }
    else if (b.act === 'check') return { ms: 60 }
    else if (b.act === 'look') { if ('on' in b) look.on = b.on; if ('text' in b) look.text = b.text; if (b.agent) look.agent = b.agent }
    else if (b.act === 'set') { for (const k of ['hear', 'paused', 'updates']) if (k in b) settings[k] = b[k]; if ('welcomed' in b) welcomed = b.welcomed }
    else if (b.act === 'newest') return { newest: true }
    else if (b.act === 'test') throw Error('This demo has no agent. Install Shade to test your own rules.')
    return {}
  }
  window.fetch = async (_, { body } = {}) => {
    try {
      const out = body ? act(JSON.parse(body)) : {}
      const sent = JSON.parse(JSON.stringify(state())) // A copy, as a server would send.
      return Response.json(body ? { ...out, state: sent } : sent)
    } catch (error) { return Response.json({ error: error.message }, { status: 409 }) }
  }
})()
