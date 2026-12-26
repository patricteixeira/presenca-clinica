"""CSS compartilhado da interface do Presença Clínica."""

WEB_APP_CSS = """
:root {
  --text: "Synapsis", "Segoe UI", Arial, sans-serif;
  --display: "Merchant", "Merchant Typeface", Georgia, serif;
  --paper: #f8f7f3;
  --ink: #1a1a18;
  --muted: #60605b;
  --rule: #d5d4cc;
  --edge: #aaa9a0;
  --accent: #e54624;
  --link: #b33219;
  --wash: #efeee8;
  --danger: #9d261b;
  --success: #1f644a;
  --unit: clamp(22px, 3.4vw, 52px);
  --mono: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body {
  margin: 0;
  color: var(--ink);
  background: var(--paper);
  font: 400 1rem/1.5 var(--text);
  letter-spacing: .005em;
  -webkit-font-smoothing: antialiased;
}
::selection { color: var(--ink); background: #ffcab9; }
a { color: inherit; font-weight: 500; text-decoration-thickness: 1px; text-underline-offset: .24em; }
a:hover, summary:hover { color: var(--link); }
:focus-visible { outline: 2px solid var(--link); outline-offset: 4px; }
main:focus { outline: none; }
.skip { position: fixed; z-index: 10; top: 8px; left: 8px; padding: 12px; background: white; transform: translateY(-160%); }
.skip:focus { transform: none; }
.shell { width: min(89%, 1392px); margin: 0 auto; padding-bottom: var(--unit); }
.panel, .stack, .panel-grid, .topbar-right, .auth-box, .nav, main, .person-info,
.stack > *, .fields > *, .actions > *, .person > *, .panel-grid > * { min-width: 0; }
.topbar, .topbar-right, .brand, .auth-box, .nav, .header-row, .actions,
.person, .person-links, .confirmation, .selected-patient, .page-nav {
  display: flex;
  align-items: center;
  gap: 16px;
}
.topbar {
  display: grid; grid-template-columns: minmax(0,.85fr) minmax(0,2fr);
  min-height: 90px;
  gap: var(--unit);
  padding: 18px 0;
  margin-bottom: clamp(38px, 5vw, 76px);
  border-bottom: 1px solid var(--ink);
}
.brand { flex: none; gap: 10px; }
.brand-mark img { width: 37px; display: block; filter: brightness(.14); }
.brand-copy { display: grid; gap: 2px; }
.brand-copy strong { font-weight: 600; line-height: 1.1; font-size: 1.24rem; letter-spacing: -.015em; }
.brand-copy em, .role-badge { color: var(--muted); font-size: .78rem; font-style: normal; }
.topbar-right { flex: 1; justify-content: space-between; }
.nav { flex-wrap: wrap; gap: 2px clamp(12px, 1.8vw, 30px); }
.nav a, .auth-box a { font-size: .91rem; text-decoration: none; }
.nav a { position: relative; color: var(--muted); padding: 11px 0; font-weight: 500; }
.nav a:is(:hover,.active) { color: var(--ink); }
.nav a.active { font-weight: 600; }
.nav a.active::after {
  content: ""; position: absolute; bottom: 2px; left: 0; right: 0; height: 3px; background: var(--accent);
}
.auth-box { flex: none; gap: 20px; }
.auth-copy { display: grid; text-align: right; line-height: 1.25; max-width: 14vw; overflow-wrap: anywhere; }
.auth-copy a:hover, .auth-copy [aria-current] { text-decoration: underline; }
.logout-form { margin: 0; }
.logout-form .ghost-button { font-size: .875rem; min-height: 38px; padding: 0 15px; }
.banner { padding: 13px 16px; border-left: 3px solid var(--ink); margin: 0 0 26px; background: var(--wash); }
.banner.success { color: var(--success); border-color: currentColor; background: #e6f0e8; }
.banner.error, .error-banner { color: var(--danger); border-color: currentColor; background: #fbe8de; }

/* A escala e as linhas de base separam as seções, inclusive sem divisórias. */
h1, h2, p { margin: 0; }
h1, h2 { text-wrap: balance; overflow-wrap: anywhere; }
h1, .access .brand-copy strong { font-family: var(--display); font-weight: 400; letter-spacing: -.035em; }
h1 { font-size: clamp(2.7rem, 5.5vw, 5.75rem); line-height: 1.05; word-spacing: .045em; }
h1::after, .access .brand-copy strong::after { content: "."; color: var(--accent); margin-left: .02em; }
h1:has(.count)::after { content: none; }
h2 { font-size: clamp(1.55rem, 2.35vw, 2.15rem); line-height: 1.12; font-weight: 500; letter-spacing: -.014em; }
strong { font-weight: 600; }
.eyebrow, .page-stat span, th, .index, .demo-tag {
  font: 500 .75rem/1.4 var(--text); text-transform: uppercase; letter-spacing: .085em;
}
.eyebrow { display: flex; align-items: center; gap: 10px; margin-bottom: 17px; }
.eyebrow::before { content: ""; width: 22px; height: 2px; background: var(--accent); }
.lead, .muted, .field-hint, .panel > p:not(.eyebrow) { color: var(--muted); line-height: 1.5; text-wrap: pretty; }
.lead, .panel > h1 + p, .panel > h2 + p { max-width: 63ch; margin-top: 14px; }
.page-header {
  display: flex; align-items: flex-end; gap: 28px; justify-content: space-between;
  padding-bottom: var(--unit); margin-bottom: calc(var(--unit) * .8); border-bottom: 1px solid var(--ink);
}
.page-header h1 { font-size: clamp(2.65rem, 4.9vw, 5rem); }
.page-copy { flex: 1; min-width: 0; }
.page-meta { display: flex; gap: 20px 28px; flex-wrap: wrap; justify-content: end; max-width: 40%; }
.page-stat { min-width: 0; max-width: 100%; display: grid; gap: 6px; }
.page-stat span { font-size: .69rem; color: var(--muted); }
.page-stat strong { overflow-wrap: anywhere; font-size: clamp(1.3rem, 2vw, 2rem); line-height: 1.08; letter-spacing: -.012em; }
.page-stat strong, .activity-time, td, .count { font-variant-numeric: tabular-nums; }
.count { color: var(--link); vertical-align: top; display: inline-block; padding-top: .23em; font: 500 .34em/1 var(--text); letter-spacing: 0; }
.header-row, .actions, .page-nav { flex-wrap: wrap; gap: 12px; }
.header-row { justify-content: space-between; margin-bottom: 22px; }
.actions.spaced-top, .table-wrap.spaced-top, .keyline-list, .panel > .stack { margin-top: 24px; }
.panel-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: var(--unit); }
.panel-grid.narrow-left { grid-template-columns: minmax(0,.8fr) minmax(0,1.35fr); }
.panel-grid.auth-layout { grid-template-columns: minmax(0,1.12fr) minmax(0,.88fr); gap: 8vw; }
.auth-layout h1, .auth-grid h1 { font-size: clamp(2.45rem, 4.7vw, 4.75rem); }
.auth-layout > .accent { border-top: 1px solid var(--ink); padding-top: 24px; }
.auth-grid, main > .solo { max-width: 650px; }
.auth-note form, .auth-layout .accent form, main > .solo .actions { margin-top: 18px; }
.keyline-list div { padding: 12px 0; border-top: 1px solid var(--rule); display: grid; gap: 4px; overflow-wrap: anywhere; }
.keyline-list span { color: var(--muted); }
.mfa-qr { margin: 20px 0; }
.mfa-qr svg { max-width: 100%; height: auto; background: white; }
.mfa-backup { margin-top: 18px; }
code { font: .9em/1.5 var(--mono); overflow-wrap: anywhere; }

/* O nome do produto ocupa a primeira coluna das duas etapas de entrada. */
.access .shell {
  min-height: 100svh; display: grid; align-content: center; grid-template-columns: 1.48fr 1fr;
  column-gap: min(7vw, 110px); padding: 7vh 0;
}
.access .topbar { margin: 0; padding: 0; border: 0; align-self: start; display: block; grid-column: 1; grid-row: 1 / span 4; }
.access .topbar-right { display: none; }
.access .brand { display: grid; gap: 26px; }
.access .brand-mark img { width: clamp(36px,4vw,64px); }
.access .brand-copy { gap: 30px; }
.access .brand-copy strong {
  display: block; font-size: min(9.3vw, 9.2rem); max-width: 5.25em;
  line-height: .93; margin-left: -.035em;
}
.access .brand-copy em { font: 500 .78rem/1.4 var(--text); text-transform: uppercase; letter-spacing: .09em; }
.access main, .access .banner { grid-column: 2; }
.sign-in { border-top: 1px solid var(--ink); padding-top: 20px; }
.sign-in h1 { font-size: clamp(1.7rem, 3.28vw, 3.15rem); }
.sign-in form.stack { margin: 30px 0 20px; }
.sign-in form.stack + form.stack { margin: 0; }
.sign-in > a { font-size: .92rem; }
.sign-in button { width: 100%; justify-content: space-between; }
.sign-in button span { font-size: 1.35rem; font-weight: 400; }

/* Formulários. */
.stack { display: grid; gap: 18px; }
.fields { display: grid; gap: 18px 24px; grid-template-columns: repeat(2,minmax(0,1fr)); }
label { display: grid; gap: 7px; font-weight: 500; font-size: .94rem; min-width: 0; }
label small, summary small { color: var(--muted); font-size: .84rem; font-weight: 400; }
input, select, textarea, button { font: inherit; }
input:not([type=checkbox]), select, textarea {
  width: 100%; min-width: 0; padding: 13px 14px; font-size: 1rem; font-weight: 400; border-radius: 3px;
  border: 1px solid var(--edge); background: transparent; color: var(--ink); line-height: 1.35;
}
input::placeholder, textarea::placeholder { color: #696963; opacity: 1; }
input:focus-visible, select:focus-visible, textarea:focus-visible { outline-offset: 1px; }
input[type=checkbox] { accent-color: var(--ink); width: 18px; height: 18px; margin: 0; flex: none; }
textarea { min-height: 105px; resize: vertical; }
button, .ghost, .ghost-button, .primary {
  min-height: 46px; display: inline-flex; align-items: center; justify-content: center; gap: 10px;
  cursor: pointer; padding: 11px 20px; text-align: center; font: 500 .94rem/1.35 var(--text);
  letter-spacing: 0; border: 1px solid var(--ink); border-radius: 3px;
  color: white; background: var(--ink); text-decoration: none;
}
.ghost, .ghost-button { background: transparent; color: var(--ink); border-color: var(--edge); }
button:not(:disabled):hover, .primary:hover { background: #373732; border-color: #373732; color: white; }
.ghost:hover, .ghost-button:not(:disabled):hover, button.ghost:not(:disabled):hover {
  color: var(--ink); background: var(--wash); border-color: var(--ink);
}
button:disabled { cursor: not-allowed; opacity: .58; }
.danger-zone { margin-top: 28px; padding-top: 18px; border-top: 1px solid var(--rule); }
.danger-button, .danger-link, .danger-zone button.ghost { border-color: var(--danger); }
.danger-button { background: var(--danger); }
.danger-link, .danger-zone button.ghost { color: var(--danger); }
.danger-zone > p { margin-bottom: 12px; }
summary { cursor: pointer; font-weight: 500; }
summary::marker { color: var(--muted); }
summary small { margin-left: 8px; }
details[open] > summary { margin-bottom: 12px; }
.stack > details { border-top: 1px solid var(--rule); }
.stack > details > summary { padding: 16px 0 3px; }
details > .fields { margin-bottom: 14px; }
/* Consulta, cadastro e conferência. */
.lookup-panel { margin-bottom: clamp(38px,5vw,76px); }
.lookup-panel h1 { font-size: clamp(2.7rem,6vw,6.35rem); }
.opening h1 { font-size: clamp(3.15rem,7.8vw,7.6rem); margin-left: -.046em; }
.opening .lead { font-size: clamp(1rem,1.25vw,1.19rem); }
.lookup-panel > a { display: inline-block; margin-top: 20px; }
.lookup { display: grid; grid-template-columns: minmax(0,1fr) auto auto; gap: 12px; margin-top: 32px; }
.lookup-input { position: relative; font-weight: 400; }
.lookup-input svg { position: absolute; left: 2px; top: 50%; transform: translateY(-50%); }
.lookup-input input[type=search] {
  font-size: clamp(1.15rem,1.6vw,1.55rem); min-height: 54px; padding: 9px 6px 9px 38px;
  border: none; border-bottom: 1px solid var(--ink); border-radius: 0; letter-spacing: 0;
}
.lookup .ghost span { font-size: 1.3rem; line-height: 1; }
.recent { display: grid; grid-template-columns: minmax(0,.85fr) minmax(0,2fr); gap: var(--unit); border-top: 1px solid var(--ink); }
.recent .header-row { align-content: start; padding-top: 24px; flex-direction: column; align-items: start; gap: 22px; }
.recent h2 { font-size: clamp(2.3rem,3.4vw,3.4rem); max-width: 7em; letter-spacing: -.02em; line-height: 1.05; }
.recent a, .person-links { font-size: .92rem; }
.recent a { display: inline-flex; align-items: center; gap: 10px; text-decoration: none; }
.recent a span { font-size: 1.35em; line-height: 1; }
.recent > .muted { padding-top: 24px; }
.activity { list-style: none; margin: 0; padding: 0; }
.activity li {
  display: grid; grid-template-columns: 32px minmax(0,1fr) auto auto; align-items: center;
  column-gap: clamp(14px,2vw,34px); row-gap: 4px; border-bottom: 1px solid var(--rule); padding: 19px 0;
}
.index { color: var(--muted); letter-spacing: 0; }
.activity strong { font-size: clamp(1.12rem,1.6vw,1.48rem); font-weight: 500; letter-spacing: -.008em; overflow-wrap: anywhere; }
.activity-time { font: .89rem/1.4 var(--text); font-variant-numeric: tabular-nums; color: var(--muted); }
.activity a { justify-self: end; }
.activity li:hover strong, .activity li:focus-within strong { color: var(--link); }
.directory { border-top: 1px solid var(--ink); }
.directory > h2 { margin: 28px 0 12px; }
.person, .selected-patient { justify-content: space-between; flex-wrap: wrap; padding: 24px 0; border-bottom: 1px solid var(--rule); }
.person-info { flex: 1 1 370px; overflow-wrap: anywhere; }
.person-info h2 { font-size: clamp(1.45rem,2.1vw,2rem); }
.person-info h2 a { text-decoration: none; }
.person-info h2 a:hover { text-decoration: underline; }
.person-info p, .selected-patient p, .confirmation p { margin: 7px 0; font-size: .94rem; color: var(--muted); }
.person-info summary { font-size: .9rem; }
.person-links { gap: 18px; flex-wrap: wrap; }
.registration, .workstation { max-width: 1060px; margin-inline: auto; }
.registration form > .actions { border-top: 1px solid var(--ink); padding-top: 24px; }
.registration .fields { row-gap: 22px; }
.registration .sample { padding: 20px 24px; background: var(--wash); margin: 8px 0; }
.demo-tag { font-size: .7rem; margin-left: 8px; color: var(--link); }
.field-hint { font-size: .9rem; }
#sample-help { margin: 9px 0 0; }
.workstation { max-width: 880px; }
.workstation h1 { font-size: clamp(2.65rem,5.6vw,4.95rem); }
.workstation #sample-help { margin-top: -10px; }
.selected-patient { border-block: 1px solid var(--ink); margin: 32px 0 24px; overflow-wrap: anywhere; }
.selected-patient p { margin-bottom: 0; }
.confirmation { gap: 18px; margin-bottom: 22px; align-items: baseline; }
.confirmation .check { color: var(--success); font-size: clamp(2rem,4.2vw,4rem); line-height: 1; }
.confirmation p { font-size: 1.2rem; color: var(--ink); margin-top: 20px; overflow-wrap: anywhere; }
.confirmation h1::after { color: var(--success); }
.photo-capture { display: grid; gap: 12px; width: min(100%, 220px); }
.photo-frame { display: grid; place-items: center; aspect-ratio: 3 / 4; background: var(--wash); overflow: hidden; }
.photo-frame img, .photo-frame video { width: 100%; height: 100%; object-fit: cover; }
.patient-history-photo { width: 100%; max-height: 260px; object-fit: contain; margin-top: 20px; }
.procedure-widget { display: grid; gap: 16px; padding: 20px; background: var(--wash); }
.procedure-options, .procedure-selected-list { display: grid; gap: 8px; }
.procedure-options { max-height: 320px; overflow-y: auto; padding: 5px; }
.procedure-option, .procedure-chip { display: flex; gap: 14px; align-items: center; padding: 12px; background: var(--paper); }
.procedure-option span span { display: block; color: var(--muted); font-size: .86rem; }
.procedure-option:has(:checked) { box-shadow: inset 3px 0 var(--ink); }
.procedure-chip { flex-wrap: wrap; }
.procedure-chip button { margin-left: auto; }

/* Listas, resumos e documentos. */
.table-wrap { overflow: auto; max-width: 100%; }
table { width: 100%; border-collapse: collapse; text-align: left; }
th, td { padding: 15px 12px; border-bottom: 1px solid var(--rule); vertical-align: top; }
thead th { color: var(--muted); font-size: .69rem; border-bottom-color: var(--ink); }
tbody th { font: inherit; font-weight: 600; text-transform: none; letter-spacing: inherit; }
td, tbody th { font-size: .91rem; overflow-wrap: anywhere; }
td code { font-size: .85rem; }
tbody tr:hover, tbody tr:focus-within { background: var(--wash); }
tr.selected { background: #f5e9df; box-shadow: inset 3px 0 var(--accent); }
th:first-child, td:first-child { padding-left: 8px; }
.ledger { grid-template-columns: minmax(0,1.8fr) minmax(0,1fr); }
.ledger table { min-width: 590px; }
.ledger td:nth-child(3) { min-width: 95px; }
.ledger td:nth-child(4), .ledger td:nth-child(5) { white-space: nowrap; font-size: .83rem; }
.ledger .header-row h2 { margin-right: auto; }
.ledger .accent { background: var(--wash); padding: 24px; align-self: start; }
.ledger .header-row a:not(.ghost) { margin-top: 8px; }
.receipt { font: .875rem/1.65 var(--mono); margin: 18px 0 0; padding: 16px 0; border-block: 1px dashed var(--edge); white-space: pre-wrap; overflow-wrap: anywhere; }
.audit-log table { table-layout: fixed; min-width: 990px; }
.audit-log th:nth-child(1), .audit-log th:nth-child(3) { width: 15%; }
.audit-log th:nth-child(2) { width: 21%; }
.audit-log th:nth-child(4) { width: 17%; }
.audit-log td code { font-size: .81rem; display: block; }
.audit-log td span, .audit-log td code:not(:first-child) { color: var(--muted); display: block; margin-top: 5px; }
.accounts { grid-template-columns: minmax(0,.8fr) minmax(0,1.7fr); }
.accounts .actions label, .inline-edit label, .checkbox-inline { display: flex; align-items: center; gap: 9px; }
.accounts table { table-layout: fixed; }
.accounts thead th:first-child { width: 36%; }
.accounts td, .user-summary { padding: 20px 12px 20px 0; }
.accounts th { padding-inline: 0; }
.user-summary { font-weight: 400; }
.user-summary > * { display: block; overflow-wrap: anywhere; }
.user-summary strong { font-size: 1.27rem; letter-spacing: -.008em; margin-bottom: 10px; }
.user-summary span, .user-summary small { color: var(--muted); font-size: .9rem; }
.user-summary small { margin-top: 14px; max-width: 20ch; font-size: .8rem; }
.inline-edit { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); align-items: center; gap: 10px; }
.inline-edit + .inline-edit { margin-top: 10px; }
.inline-edit label, .inline-edit button, .inline-edit select { font-size: .84rem; }
.inline-edit button, .inline-edit select { min-height: 40px; padding: 8px; }
.inline-edit[action="/users/revoke-sessions"] button { grid-column: 2; }
.history-filter-grid { grid-template-columns: 1.15fr 1.25fr .8fr; gap: 12px; }
.history-filter-grid input { padding-inline: 8px; }
.page-nav { justify-content: end; margin-top: 22px; font-size: .91rem; }
.page-nav span { font-variant-numeric: tabular-nums; }

@media (prefers-reduced-motion: no-preference) {
  a, button, .ghost, .primary, .activity strong { transition: color .16s, background-color .16s, border-color .16s; }
  .activity a span { transition: transform .16s; }
  .activity a:is(:hover,:focus-visible) span { transform: translate(2px,-2px); }
}
@media (max-width: 1190px) {
  .shell { width: 92%; }
  .topbar { display: flex; gap: 24px; }
  .nav { column-gap: 15px; }
  .auth-box { gap: 12px; }
  .ledger { grid-template-columns: minmax(0,1.65fr) minmax(0,1fr); }
  .accounts { grid-template-columns: 1fr; }
  .accounts .stack[action="/users"] { grid-template-columns: repeat(2,minmax(0,1fr)); align-items: start; }
}
/* Em telas menores, cada evento inclui os rótulos das colunas. */
@media (max-width: 1080px) {
  .audit-log table, .audit-log tbody { display: block; min-width: 0; }
  .audit-log thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
  .audit-log tr { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 18px; padding: 22px 0; border-bottom: 1px solid var(--ink); }
  .audit-log td { padding: 0; border: 0; }
  .audit-log td:last-child { grid-column: 1/-1; }
  .audit-log td[data-label]::before {
    content: attr(data-label); display: block; margin-bottom: 5px; color: var(--muted);
    font: 500 .71rem/1.4 var(--text); text-transform: uppercase; letter-spacing: .06em;
  }
}
@media (max-width: 1050px) {
  .topbar:has(.nav) { position: relative; display: block; padding-bottom: 10px; }
  .topbar-right { margin-top: 15px; }
  .auth-box { position: absolute; top: 17px; right: 0; max-width: 50%; }
  .auth-copy { max-width: 30vw; }
  .auth-copy a { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nav { column-gap: 25px; }
  .ledger { grid-template-columns: 1fr; }
  .panel-grid.narrow-left:not(.auth-layout) { grid-template-columns: 1fr; }
  .recent { grid-template-columns: minmax(0,1fr) minmax(0,2.55fr); }
  .activity li { column-gap: 12px; }
}
@media (max-width: 820px) {
  .shell { width: calc(100% - 44px); }
  .lookup { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px 10px; }
  .lookup-input, .lookup button:last-child { grid-column: 1/-1; }
  .recent { grid-template-columns: 1fr; gap: 12px; }
  .recent .header-row { flex-direction: row; align-items: center; margin: 0; gap: 12px; }
  .recent h2 { font-size: 1.9rem; max-width: none; }
  .activity li { padding: 16px 0; }
  .page-header { align-items: stretch; flex-direction: column; }
  .page-meta { max-width: none; justify-content: start; }
  .panel-grid.auth-layout { grid-template-columns: minmax(0,1fr); }
  .access .shell { grid-template-columns: minmax(0,1fr); width: min(calc(100% - 48px), 510px); align-content: start; padding-top: 6vh; }
  .access .topbar, .access main, .access .banner { grid-column: 1; grid-row: auto; }
  .access .topbar { margin-bottom: 36px; }
  .access .brand { position: relative; }
  .access .brand-mark { position: absolute; top: 0; right: 0; }
  .access .brand-copy { gap: 18px; }
  .access .brand-copy strong { font-size: clamp(3.2rem,15.5vw,6.2rem); }
  .access .brand-copy em { font-size: .72rem; }
  .sign-in h1 { font-size: clamp(1.68rem, 8.35vw, 2.85rem); }
  .sign-in form.stack { margin-top: 22px; }
  .fields { gap: 16px; }
  .person-links { width: 100%; }
  .person-links .primary { margin-left: auto; }
  .activity-time { font-size: .81rem; }
}
@media (max-width: 620px) {
  .shell { width: calc(100% - 36px); }
  .topbar { min-height: auto; margin-bottom: 32px; }
  .brand { gap: 6px; }
  .brand-mark img { width: 28px; }
  .brand-copy strong { font-size: 1rem; }
  .brand-copy em, .role-badge { font-size: .71rem; }
  .nav { column-gap: 18px; }
  .nav:has(> :nth-child(5)) { display: grid; grid-template-columns: repeat(3,1fr); justify-items: start; width: 100%; }
  .nav a { font-size: .87rem; }
  .auth-box { gap: 9px; }
  .auth-copy { max-width: calc(43vw - 66px); }
  .auth-copy a { font-size: .83rem; }
  .logout-form .ghost-button { padding: 0 10px; }
  .eyebrow { font-size: .71rem; margin-bottom: 12px; }
  .opening h1, .lookup-panel h1 { font-size: clamp(2.85rem,12vw,4.6rem); }
  .opening h1 { font-size: clamp(2.25rem,11.8vw,4.75rem); }
  .lookup { margin-top: 20px; }
  .lookup button, .lookup .ghost { padding: 10px 5px; font-size: .875rem; gap: 3px; }
  .lookup .ghost span { font-size: 1rem; }
  .recent h2 { font-size: 1.55rem; }
  .recent .header-row { align-items: start; flex-direction: column; }
  .activity li { grid-template-columns: 22px minmax(0,1fr) auto; column-gap: 9px; }
  .activity strong { font-size: 1.07rem; }
  .activity a, .recent a { font-size: .86rem; gap: 6px; }
  .activity a { grid-column: 3; grid-row: 1/3; padding: 10px 0; }
  .activity-time { grid-column: 2; }
  .fields, .history-filter-grid, .accounts .stack[action="/users"] { grid-template-columns: minmax(0,1fr); }
  .workstation h1, h1, .page-header h1, .auth-layout h1 { font-size: clamp(2.3rem,10vw,3.45rem); }
  .registration .sample, .procedure-widget, .ledger .accent { padding: 16px; }
  .person-links, .actions { gap: 12px; }
  .person-links .primary, .actions > * { flex: 1 1 100%; }
  .confirmation { display: block; }
  .table-wrap table, .table-wrap tbody { display: block; min-width: 0; }
  .table-wrap thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
  .ledger tr, .narrow-left tr {
    display: grid; grid-template-columns: minmax(0,1fr) auto; align-items: center;
    gap: 4px 12px; padding: 16px 10px; border-bottom: 1px solid var(--rule);
  }
  .ledger :is(td,tbody th), .narrow-left :is(td,tbody th) { padding: 0; border: 0; min-width: 0; }
  .ledger tbody th, .narrow-left tbody th { font-size: 1.04rem; }
  .ledger td:first-child:not(.empty) { grid-area: 1/2; justify-self: end; color: var(--muted); font: .8rem var(--text); }
  .ledger td:first-child:not(.empty)::before { content: "#"; }
  .ledger td:nth-child(4), .ledger td:nth-child(5) { grid-column: 1; white-space: normal; color: var(--muted); }
  .ledger td:last-child:not(.empty) { grid-area: 2/2/5; }
  .ledger td a { display: block; padding: 12px 0; }
  .table-wrap .empty, .narrow-left td:last-child { grid-column: 1/-1; }
  .narrow-left td:nth-child(3), .narrow-left td:last-child { color: var(--muted); }
  .audit-log tr { grid-template-columns: 1fr 1fr; gap: 14px; }
  .audit-log td:nth-child(n+3) { grid-column: 1/-1; }
  .accounts tr { display: block; }
  .accounts td, .accounts .user-summary { display: block; width: 100%; padding: 16px 0; }
  .accounts .user-summary { border: none; }
  .user-summary strong { margin-bottom: 4px; }
  .user-summary small { max-width: none; margin-top: 4px; }
  .inline-edit[action="/users/revoke-sessions"] button { grid-column: 1/-1; }
}
@media (max-width: 385px) {
  .audit-log tr { grid-template-columns: minmax(0,1fr); }
  .role-badge, .workspace .brand-copy em { display: none; }
  .auth-box { top: 13px; gap: 7px; }
  .topbar .brand-copy strong { font-size: .88rem; }
  .access .brand-copy strong { font-size: 14.5vw; }
  .nav { column-gap: 13px; }
  .lookup .ghost span { display: none; }
  .lookup button, .lookup .ghost { font-size: .81rem; }
  .access .brand-mark img { width: 25px; }
}
"""
