"""CSS compartilhado da interface do Presença Clínica."""

WEB_APP_CSS = """
          :root {
            --bg: #f3f6fa; --surface: #fff; --surface-muted: #f6f8fb;
            --ink: #172f48; --muted: #50667b; --line: #d8e3ed; --line-strong: #a7bacc;
            --brand: #155ab2; --brand-strong: #183854; --brand-soft: #eaf2fe;
            --success-soft: #e0f6ee; --danger-soft: #fff0ee; --danger: #922f34;
          }
          * { box-sizing: border-box; }
          [hidden] { display: none !important; }
          body { margin: 0; background: var(--bg); color: var(--ink); font: 1rem/1.45 "Segoe UI Variable Text", "Segoe UI", sans-serif; }
          a { color: var(--brand); text-decoration: none; font-weight: 600; }
          a:hover { text-decoration: underline; text-underline-offset: .2em; }
          a:focus-visible, button:focus-visible, summary:focus-visible { outline: 3px solid var(--brand); outline-offset: 4px; }
          code { background: #eaf0f6; border-radius: 5px; padding: .14rem .4rem; }
          .shell { max-width: 1280px; margin: 0 auto; padding: 0 32px 44px; }
          .topbar, .topbar-right, .auth-box, .nav { display: flex; align-items: center; flex-wrap: wrap; }
          .topbar { gap: 20px; padding: 20px 0; margin-bottom: 32px; border-bottom: 1px solid var(--line); }
          .topbar-right { flex: 1; justify-content: space-between; gap: 12px; }
          .nav { gap: 2px; }
          .nav a { padding: 10px 12px; border-radius: 9px; color: var(--muted); }
          .nav a.active, .nav a:hover { background: #dfeafa; color: #114b95; text-decoration: none; }
          .auth-box { gap: 12px; overflow-wrap: anywhere; font-size: .91rem; }
          .role-badge { color: var(--muted); }
          .logout-form .ghost-button { padding: 0 14px; min-height: 40px; }
          .panel, .panel-grid { min-width: 0; }
          .panel { border: 1px solid var(--line); border-radius: 18px; background: var(--surface); padding: clamp(18px, 2.5vw, 32px); box-shadow: 0 3px 8px #18385406; }
          .panel-grid { display: grid; gap: 18px; margin-bottom: 18px; }
          .panel h1, .panel h2 { margin: 0; color: var(--ink); line-height: 1.18; letter-spacing: -.035em; text-wrap: balance; overflow-wrap: anywhere; }
          .panel h1 { font-size: clamp(1.65rem, 3vw, 2.25rem); }
          .panel h2 { font-size: 1.3rem; }
          .panel .lead { margin: 10px 0 22px; }
          .page-header { display: flex; gap: 18px; justify-content: space-between; align-items: flex-end; margin-bottom: 18px; }
          .page-copy { max-width: 760px; }
          .page-copy h1 { margin: 0; font-family: "Bahnschrift", "Aptos Display", "Segoe UI", sans-serif; font-size: clamp(2rem, 3.2vw, 3rem); letter-spacing: -.04em; line-height: .98; }
          .page-meta { display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; }
          .page-stat { min-width: 152px; padding: 14px 16px; border: 1px solid var(--line); border-radius: 18px; background: rgba(255,255,255,.78); }
          .page-stat span { display: block; color: var(--muted); font-size: .78rem; text-transform: uppercase; letter-spacing: .12em; margin-bottom: 6px; }
          .page-stat strong { display: block; color: var(--brand-strong); font-size: 1.4rem; line-height: 1; }
          .brand { display: flex; align-items: center; gap: 12px; flex: 0 0 auto; }
          .brand-mark { display: grid; place-items: center; width: 44px; height: 44px; flex: 0 0 auto; }
          .brand-mark img { display: block; width: 100%; height: 100%; object-fit: contain; object-position: center; }
          .brand-copy { display: grid; gap: 4px; min-width: 0; }
          .brand-copy strong { display: block; width: fit-content; color: var(--brand-strong); font-family: "Bahnschrift", "Aptos Display", "Segoe UI", sans-serif; font-size: 1.36rem; font-weight: 700; line-height: 1.1; letter-spacing: -.035em; }
          .brand-copy em { display: block; color: var(--muted); font-style: normal; font-size: .86rem; letter-spacing: .015em; }
          .panel-grid { grid-template-columns: 1.05fr 1fr; }
          .panel-grid.narrow-left { grid-template-columns: .95fr 1.2fr; }
          .eyebrow { margin: 0 0 10px; color: var(--brand); text-transform: uppercase; letter-spacing: .16em; font-size: .78rem; font-weight: 800; }
          .lead, .muted, .field-hint { color: var(--muted); line-height: 1.65; }
          .panel-head { display: flex; justify-content: space-between; gap: 14px; align-items: flex-start; margin-bottom: 14px; }
          .accent { background: linear-gradient(180deg, rgba(248,251,253,.98), rgba(241,246,250,.94)); }
          .keyline-list { display: grid; gap: 10px; }
          .keyline-list div { display: grid; gap: 4px; padding: 14px; border-radius: 10px; background: var(--surface-muted); overflow-wrap: anywhere; }
          .keyline-list span { color: var(--muted); }
          .stack { display: grid; gap: 14px; }
          label { display: grid; gap: 8px; font-weight: 700; color: var(--ink); }
          input, select, textarea, button, .ghost, .ghost-button { width: 100%; font: inherit; border-radius: 10px; }
          input, select, textarea { border: 1px solid var(--line-strong); background: white; padding: 13px 14px; color: var(--ink); }
          input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 2px solid var(--brand); outline-offset: 1px; }
          textarea { min-height: 120px; resize: vertical; }
          button, .ghost, .ghost-button, .primary { min-height: 46px; border: 1px solid transparent; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; padding: 0 18px; }
          button, .primary { color: white; background: var(--brand); font-weight: 650; border-radius: 10px; }
          button:not(.ghost,.ghost-button,.danger-button):hover, .primary:hover { background: #103f84; text-decoration: none; }
          button:disabled { opacity: .6; cursor: not-allowed; }
          .actions > *, .page-nav button { width: auto; }
          .ghost:hover, .ghost-button:hover { background: var(--surface-muted); border-color: var(--brand); color: var(--brand); text-decoration: none; }
          .ghost, .ghost-button { background: white; border-color: var(--line-strong); color: var(--muted); font-weight: 700; }
          .danger-zone { margin-top: 18px; padding-top: 18px; border-top: 1px dashed var(--line-strong); }
          .danger-button { background: #7f1d1d; }
          .danger-link { border-color: #e7caca; color: #7f1d1d; }
          .actions, .header-row { display: flex; gap: 12px; flex-wrap: wrap; }
          .actions.spaced-top, .table-wrap.spaced-top { margin-top: 18px; }
          .header-row { justify-content: space-between; align-items: center; margin-bottom: 16px; }
          .history-filter-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); margin-bottom: 0; }
          .photo-capture { display: grid; gap: 12px; width: min(100%, 220px); }
          .photo-frame { position: relative; display: grid; place-items: center; width: 100%; aspect-ratio: 3 / 4; overflow: hidden; border: 1px solid var(--line-strong); border-radius: 14px; background: var(--surface-muted); }
          .photo-frame img, .photo-frame video { width: 100%; height: 100%; object-fit: cover; }
          .photo-placeholder { color: var(--muted); font-weight: 700; }
          .procedure-widget { display: grid; gap: 12px; padding: 16px; border: 1px solid var(--line); border-radius: 18px; background: var(--surface-muted); }
          .procedure-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
          .procedure-head h2 { font-size: 1.35rem; }
          .procedure-options { display: grid; gap: 8px; max-height: 320px; overflow: auto; padding-right: 2px; }
          .procedure-option { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: 14px; background: white; }
          .procedure-option input { width: auto; min-height: auto; }
          .procedure-option span { min-width: 0; }
          .procedure-option span span { display: block; color: var(--muted); font-size: .9rem; line-height: 1.35; }
          .procedure-selected-list { display: grid; gap: 8px; }
          .procedure-chip { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 14px; background: white; }
          .procedure-chip span { color: var(--muted); font-size: .9rem; line-height: 1.35; }
          .procedure-chip button { width: auto; min-height: 34px; padding: 0 12px; border-radius: 12px; }
          .procedure-empty { padding: 10px 12px; border: 1px dashed var(--line-strong); border-radius: 14px; background: white; }
          .patient-history-photo { display: block; width: 100%; max-height: 260px; object-fit: cover; border: 1px solid var(--line); border-radius: 18px; margin-bottom: 16px; background: var(--surface-muted); }
          .table-wrap { overflow: auto; border: 1px solid var(--line); border-radius: 20px; background: white; }
          table { width: 100%; border-collapse: separate; border-spacing: 0; }
          th, td { padding: 15px 16px; border-bottom: 1px solid #ecf1f5; text-align: left; vertical-align: top; }
          th { background: #f8fafc; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; font-size: .78rem; font-weight: 800; }
          tbody tr:hover td { background: #fbfdff; }
          tr.selected td { background: rgba(23,95,192,.07); }
          .receipt { margin: 0; padding: 18px; border-radius: 18px; background: #132238; color: #edf3fa; white-space: pre-wrap; line-height: 1.65; overflow: auto; }
          .banner { padding: 14px 16px; border-radius: 18px; margin-bottom: 18px; border: 1px solid var(--line); }
          .banner.success { background: var(--success-soft); color: #17654e; }
          .banner.error { background: var(--danger-soft); color: var(--danger); }
          .route-list { margin: 0; padding-left: 18px; line-height: 1.9; }
          .empty { text-align: center; color: var(--muted); }
          .solo { max-width: 760px; margin: 0; }
          .auth-layout { align-items: stretch; }
          .auth-note h2 { margin-bottom: 10px; }
          .auth-copy { display: grid; gap: 2px; }
          .auth-copy strong { color: var(--ink); }
          .logout-form { margin: 0; }
          .mfa-qr svg { max-width: 100%; height: auto; }
          .lead code { overflow-wrap: anywhere; }
          .page-nav { display: flex; gap: 10px; align-items: center; justify-content: flex-end; margin-top: 16px; flex-wrap: wrap; }
          .page-nav a, .page-nav span { padding: 8px 12px; border-radius: 999px; border: 1px solid var(--line-strong); background: white; }
          .checkbox-inline { display: flex; align-items: center; gap: 10px; }
          .checkbox-inline input { width: auto; min-height: auto; }
          .inline-edit { display: grid; gap: 10px; min-width: 240px; }
          .sign-in { max-width: 460px; margin: clamp(30px,8vh,90px) auto 0; }
          .sign-in form { margin: 18px 0; }
          .sign-in button { width: 100%; }
          .lookup-panel, .recent, .directory { max-width: 1070px; margin: 0 auto 22px; }
          .lookup-panel { background: linear-gradient(108deg, #fff 35%, #eff6ff); }
          .lookup-panel > a { display: inline-block; margin-top: 16px; }
          .lookup { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 12px; margin-top: 20px; }
          .lookup-input { position: relative; font-weight: 400; }
          .lookup-input svg { position: absolute; left: 16px; top: 50%; transform: translateY(-50%); color: var(--muted); }
          .lookup-input input { padding-left: 48px; min-width: 0; }
          .lookup .ghost { gap: 6px; color: var(--brand); }
          .lookup .ghost span { font-size: 1.35rem; }
          .activity { list-style: none; margin: 0; padding: 0; }
          .activity li { display: grid; grid-template-columns: auto minmax(0,1fr) auto auto; align-items: center; gap: 16px; padding: 16px 0; border-top: 1px solid var(--line); }
          .activity li:last-child, .person:last-child { padding-bottom: 0; }
          .activity strong, .person-info { overflow-wrap: anywhere; }
          .activity-time { font-variant-numeric: tabular-nums; color: var(--muted); margin-right: 24px; }
          .check { border-radius: 50%; width: 30px; height: 30px; display: grid; place-items: center; color: #136047; background: var(--success-soft); font-weight: 800; }
          .count, .demo-tag { display: inline-block; background: var(--brand-soft); color: #174b87; font-size: .85rem; font-weight: 600; letter-spacing: 0; padding: 4px 10px; border-radius: 8px; vertical-align: middle; }
          .demo-tag { margin-left: 6px; }
          .person, .person-links, .selected-patient, .confirmation { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
          .person, .selected-patient { justify-content: space-between; }
          .person { padding: 18px 0; }
          .person + .person { border-top: 1px solid var(--line); }
          .person:first-child { padding-top: 0; }
          .person-info { flex: 1 1 320px; }
          .person-info h2 { font-size: 1.15rem; }
          .person-info h2 a { color: var(--brand-strong); font-weight: 700; }
          .person-info p, .selected-patient p, .confirmation p { margin: 6px 0; color: var(--muted); }
          .person-links, .person-info p, .person-info summary { font-size: .92rem; }
          .workstation { max-width: 720px; margin: 0 auto; }
          .selected-patient { margin-bottom: 22px; padding: 20px; background: #f1f6fc; border-radius: 12px; border-left: 4px solid var(--brand); }
          .confirmation .check { width: 48px; height: 48px; font-size: 1.45rem; }
          .confirmation { margin-bottom: 20px; }
          .confirmation p, .receipt { overflow-wrap: anywhere; }
          .registration { max-width: 960px; margin: 0 auto; }
          .fields { display: grid; gap: 16px; grid-template-columns: 1fr 1fr; }
          .fields > *, .stack > *, .actions > *, .nav, .person > * { min-width: 0; }
          input, select, textarea { font-weight: 400; }
          .sample { margin: 8px 0; padding: 18px; background: var(--surface-muted); border-radius: 12px; }
          #sample-help { font-size: .94rem; margin: 6px 0 0; }
          .workstation #sample-help { margin-top: -8px; }
          summary { color: var(--brand); cursor: pointer; font-weight: 600; }
          summary small { margin-left: 8px; color: var(--muted); font-weight: 400; }
          .stack > details { border-top: 1px solid var(--line); }
          .stack > details summary { padding: 12px 0 6px; }
          details[open] > summary { margin-bottom: 10px; }
          details > .fields { margin-bottom: 14px; }
          .registration form > .actions { padding-top: 22px; border-top: 1px solid var(--line); }
          @media (max-width: 1120px) {
            .topbar { position: relative; display: block; }
            .topbar-right { margin-top: 12px; }
            .auth-box { position: absolute; top: 22px; right: 0; max-width: 52%; }
            .auth-copy { max-width: 180px; }
            .auth-copy a { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
          }
          @media (max-width: 980px) {
            .panel-grid, .panel-grid.narrow-left, .auth-layout { grid-template-columns: minmax(0,1fr); }
            .page-header { flex-direction: column; align-items: flex-start; }
            .page-meta { justify-content: flex-start; }
            .procedure-chip, .procedure-option { grid-template-columns: auto minmax(0, 1fr); }
            .procedure-chip button { grid-column: 2; }
          }
          @media (max-width: 760px) {
            .shell { padding: 0 14px 28px; }
            .topbar { padding: 16px 0; margin-bottom: 18px; }
            .role-badge { display: none; }
            .auth-box { top: 18px; gap: 6px; }
            .brand-mark { width: 36px; height: 36px; }
            .brand-copy strong { font-size: 1.13rem; }
            .brand-copy em { font-size: .78rem; }
            .nav { width: 100%; }
            .nav a { padding: 10px; font-size: .92rem; }
            .lookup, .fields { grid-template-columns: minmax(0,1fr); }
            .activity li { grid-template-columns: auto minmax(0,1fr) auto; gap: 4px 10px; }
            .activity-time { grid-column: 2; margin: 0; font-size: .85rem; }
            .activity li a { grid-column: 3; grid-row: 1 / 3; font-size: .88rem; }
            .activity li .check { grid-row: 1 / 3; }
            .person-links { gap: 14px; }
            .actions > *, .person-links .primary { flex: 1 1 100%; }
          }
          @media (max-width: 570px) {
            .auth-copy { max-width: 19vw; }
            .logout-form .ghost-button { padding: 0 10px; }
            .topbar .brand { gap: 7px; }
            .lookup-input input { padding-left: 38px; }
            .lookup-input svg { left: 10px; }
            .activity li a span { display: none; }
          }
"""
