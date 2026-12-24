"""CSS compartilhado da interface do Presença Clínica."""

WEB_APP_CSS = """
          :root {
            --bg: #f4f7fb; --surface: rgba(255,255,255,.94); --surface-muted: #f7fafc;
            --ink: #1d2b49; --muted: #54677b; --line: #d9e1ea; --line-strong: #c4cfdb;
            --brand: #175fc0; --brand-strong: #183854; --brand-soft: #e6effc;
            --success-soft: #e8f6f2; --danger-soft: #f9eaea; --danger: #9a4f53;
            --shadow: 0 18px 45px rgba(19, 34, 56, .08);
          }
          * { box-sizing: border-box; }
          html { background: var(--bg); }
          body { margin: 0; font-family: "Aptos", "Segoe UI Variable Text", "Segoe UI", sans-serif; color: var(--ink);
            background:
              radial-gradient(circle at top left, rgba(23,95,192,.08), transparent 18%),
              linear-gradient(180deg, #f8fbfd 0%, #eef3f8 56%, #f8fafc 100%);
            letter-spacing: -.01em; }
          a { color: var(--brand-strong); text-decoration: none; }
          code { background: rgba(24,56,84,.06); border-radius: 9px; padding: .14rem .4rem; }
          .shell { max-width: 1380px; margin: 0 auto; padding: 28px; }
          .topbar, .panel, .metric, .hero-box { border: 1px solid var(--line); border-radius: 28px; background: var(--surface); box-shadow: var(--shadow); }
          .topbar { display: flex; gap: 20px; justify-content: space-between; align-items: center; margin-bottom: 20px; padding: 20px 24px; }
          .topbar-right { display: flex; gap: 14px; align-items: center; justify-content: flex-end; flex-wrap: wrap; flex: 1; }
          .page-header { display: flex; gap: 18px; justify-content: space-between; align-items: flex-end; margin-bottom: 18px; }
          .page-copy { max-width: 760px; }
          .page-copy h1 { margin: 0; font-family: "Bahnschrift", "Aptos Display", "Segoe UI", sans-serif; font-size: clamp(2rem, 3.2vw, 3rem); letter-spacing: -.04em; line-height: .98; }
          .page-meta { display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; }
          .page-stat { min-width: 152px; padding: 14px 16px; border: 1px solid var(--line); border-radius: 18px; background: rgba(255,255,255,.78); }
          .page-stat span { display: block; color: var(--muted); font-size: .78rem; text-transform: uppercase; letter-spacing: .12em; margin-bottom: 6px; }
          .page-stat strong { display: block; color: var(--brand-strong); font-size: 1.4rem; line-height: 1; }
          .brand { display: flex; align-items: center; gap: 12px; flex: 0 0 auto; }
          .brand-mark { display: grid; place-items: center; width: 58px; height: 58px; flex: 0 0 auto; }
          .brand-mark img { display: block; width: 100%; height: 100%; object-fit: contain; object-position: center; }
          .brand-copy { display: grid; gap: 4px; min-width: 0; }
          .brand-copy strong { display: block; width: fit-content; color: var(--brand-strong); font-family: "Bahnschrift", "Aptos Display", "Segoe UI", sans-serif; font-size: clamp(1.32rem, 2vw, 1.8rem); font-weight: 700; line-height: 1.1; letter-spacing: -.035em; }
          .brand-copy em { display: block; color: var(--muted); font-style: normal; font-size: .86rem; letter-spacing: .015em; }
          .nav { display: flex; gap: 8px; flex-wrap: wrap; padding: 4px; border: 1px solid var(--line); border-radius: 20px; background: var(--surface-muted); }
          .nav a { padding: 11px 15px; border-radius: 14px; color: var(--muted); font-weight: 700; }
          .nav a.active { background: white; color: var(--brand-strong); box-shadow: 0 8px 18px rgba(24,56,84,.08); }
          .hero, .metrics, .panel-grid { display: grid; gap: 18px; margin-bottom: 18px; }
          .hero { grid-template-columns: 1.4fr 1fr; align-items: stretch; }
          .hero h1, .hero h2, .panel h1, .panel h2 { margin: 0; font-family: "Bahnschrift", "Aptos Display", "Segoe UI", sans-serif; line-height: 1.02; letter-spacing: -.035em; }
          .hero h1 { font-size: clamp(2.2rem, 5vw, 4rem); max-width: 12ch; }
          .hero-box, .panel, .metric { padding: 24px; }
          .metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); }
          .panel-grid { grid-template-columns: 1.05fr 1fr; }
          .panel-grid.narrow-left { grid-template-columns: .95fr 1.2fr; }
          .eyebrow { margin: 0 0 10px; color: var(--brand); text-transform: uppercase; letter-spacing: .16em; font-size: .78rem; font-weight: 800; }
          .lead, .muted, .field-hint { color: var(--muted); line-height: 1.65; }
          .metric { background: linear-gradient(180deg, rgba(255,255,255,.98), rgba(247,250,252,.92)); }
          .metric-value { font-size: 2.35rem; font-weight: 800; color: var(--brand-strong); letter-spacing: -.04em; }
          .panel-head { display: flex; justify-content: space-between; gap: 14px; align-items: flex-start; margin-bottom: 14px; }
          .feature-list { display: grid; gap: 12px; margin-top: 20px; }
          .feature-item { padding: 16px 18px; border: 1px solid var(--line); border-radius: 18px; background: var(--surface-muted); }
          .feature-item strong, .step-item strong, .keyline-list strong { display: block; color: var(--brand-strong); margin-bottom: 6px; }
          .feature-item span, .step-item span, .keyline-list span { color: var(--muted); line-height: 1.55; }
          .step-list, .keyline-list { display: grid; gap: 12px; }
          .step-item, .keyline-list div { display: grid; gap: 4px; padding: 14px 16px; border: 1px solid var(--line); border-radius: 18px; background: var(--surface-muted); }
          .step-item strong { display: inline-grid; place-items: center; width: 28px; height: 28px; margin-bottom: 2px; border-radius: 999px; background: var(--brand-soft); color: var(--brand-strong); }
          .mini-card { padding: 16px 18px; border-radius: 18px; background: var(--surface-muted); border: 1px solid var(--line); margin-top: 12px; }
          .mini-card strong, .mini-card span, .mini-card a { display: block; }
          .mini-card span { color: var(--muted); margin: 4px 0 8px; }
          .accent { background: linear-gradient(180deg, rgba(248,251,253,.98), rgba(241,246,250,.94)); }
          .stack { display: grid; gap: 14px; }
          label { display: grid; gap: 8px; font-weight: 700; color: var(--ink); }
          input, select, textarea, button, .ghost, .ghost-button { width: 100%; font: inherit; border-radius: 16px; }
          input, select, textarea { border: 1px solid var(--line-strong); background: white; padding: 13px 14px; color: var(--ink); }
          input:focus-visible, select:focus-visible, textarea:focus-visible { outline: 3px solid rgba(23,95,192,.14); border-color: var(--brand); }
          textarea { min-height: 120px; resize: vertical; }
          button, .ghost, .ghost-button { min-height: 46px; border: 1px solid transparent; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; padding: 0 18px; }
          button { background: var(--brand-strong); color: white; font-weight: 700; }
          .ghost, .ghost-button { background: white; border-color: var(--line-strong); color: var(--muted); font-weight: 700; }
          .danger-zone { margin-top: 18px; padding-top: 18px; border-top: 1px dashed var(--line-strong); }
          .danger-button { background: #7f1d1d; }
          .danger-link { border-color: #e7caca; color: #7f1d1d; }
          .actions, .header-row, .search-form { display: flex; gap: 12px; flex-wrap: wrap; }
          .actions.spaced-top, .table-wrap.spaced-top { margin-top: 18px; }
          .header-row { justify-content: space-between; align-items: flex-start; margin-bottom: 16px; }
          .search-form { align-items: flex-end; }
          .search-form input { min-width: 260px; }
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
          .auth-box { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 10px 14px; border: 1px solid var(--line); border-radius: 18px; background: var(--surface-muted); }
          .auth-copy { display: grid; gap: 2px; }
          .auth-copy strong { color: var(--ink); }
          .role-badge { display: inline-flex; align-items: center; padding: 8px 12px; border-radius: 999px; background: var(--brand-soft); color: var(--brand-strong); font-size: .82rem; font-weight: 800; }
          .logout-form { margin: 0; }
          .page-nav { display: flex; gap: 10px; align-items: center; justify-content: flex-end; margin-top: 16px; flex-wrap: wrap; }
          .page-nav a, .page-nav span { padding: 8px 12px; border-radius: 999px; border: 1px solid var(--line-strong); background: white; }
          .checkbox-inline { display: flex; align-items: center; gap: 10px; }
          .checkbox-inline input { width: auto; min-height: auto; }
          .inline-edit { display: grid; gap: 10px; min-width: 240px; }
          @media (max-width: 520px) { .shell { padding: 14px; } .topbar { padding: 16px; } .brand-mark { width: 44px; height: 44px; } }
          @media (max-width: 980px) { .hero, .metrics, .panel-grid, .panel-grid.narrow-left, .auth-layout { grid-template-columns: 1fr; } .topbar, .page-header { flex-direction: column; align-items: flex-start; } .topbar-right, .brand, .page-meta { width: 100%; justify-content: flex-start; } .nav { width: 100%; } .search-form { width: 100%; } .search-form input { min-width: 0; flex: 1 1 220px; } .procedure-chip, .procedure-option { grid-template-columns: auto minmax(0, 1fr); } .procedure-chip button { grid-column: 2; } }
"""
