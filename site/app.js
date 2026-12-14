(() => {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  /* nav border on scroll */
  const nav = $("#nav");
  addEventListener("scroll", () => nav.classList.toggle("scrolled", scrollY > 8), { passive: true });

  /* hero field: a grid of day-cells; cells warm up near the pointer and a trail of days keeps lighting up */
  const cv = $("#field"), cx = cv.getContext("2d");
  let W, H, cols, rows, cells, trail = [], head, dpr, running = true, mx = -999, my = -999;
  const STEP = 22, SIZE = 14;
  function size() {
    dpr = Math.min(devicePixelRatio || 1, 2);
    W = cv.clientWidth; H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr; cx.setTransform(dpr, 0, 0, dpr, 0, 0);
    cols = Math.ceil(W / STEP) + 1; rows = Math.ceil(H / STEP) + 1;
    cells = new Float32Array(cols * rows);
    for (let i = 0; i < cells.length; i++) cells[i] = Math.random() < 0.07 ? Math.random() * 0.25 : 0;
    head = { c: 2, r: rows - 3 }; trail = [];
  }
  function stepTrail() {
    // walk up and to the right, wandering a little, like a streak on a heatmap
    const moves = [[1, 0], [1, 0], [1, -1], [0, -1], [1, 1]];
    const [dc, dr] = moves[(Math.random() * moves.length) | 0];
    head.c += dc; head.r = Math.max(1, Math.min(rows - 2, head.r + dr));
    if (head.c >= cols - 1) { head.c = 1; head.r = 2 + ((Math.random() * (rows - 4)) | 0); }
    trail.push({ c: head.c, r: head.r, t: 1 });
    if (trail.length > 46) trail.shift();
  }
  function draw() {
    if (!running) return;
    cx.clearRect(0, 0, W, H);
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
      const i = r * cols + c, x = c * STEP, y = r * STEP;
      const d = Math.hypot(x + SIZE / 2 - mx, y + SIZE / 2 - my);
      const near = d < 140 ? (1 - d / 140) * 0.55 : 0;
      cells[i] = Math.max(cells[i] * 0.985, near, cells[i] > 0.02 ? cells[i] : 0);
      const v = Math.min(1, cells[i]);
      cx.fillStyle = v > 0.01 ? `rgba(227,192,141,${0.05 + v * 0.6})` : "rgba(237,232,224,0.035)";
      cx.beginPath(); cx.roundRect ? cx.roundRect(x, y, SIZE, SIZE, 3) : cx.rect(x, y, SIZE, SIZE); cx.fill();
    }
    trail.forEach((p, k) => {
      const a = (k + 1) / trail.length;
      cx.fillStyle = `rgba(227,192,141,${0.12 + a * 0.62})`;
      cx.beginPath(); cx.roundRect ? cx.roundRect(p.c * STEP, p.r * STEP, SIZE, SIZE, 3) : cx.rect(p.c * STEP, p.r * STEP, SIZE, SIZE); cx.fill();
    });
    const t = trail[trail.length - 1];
    if (t) { cx.fillStyle = "#E3C08D"; cx.beginPath(); cx.arc(t.c * STEP + SIZE / 2, t.r * STEP + SIZE / 2, 6, 0, 7); cx.fill(); }
    // fade the field behind the copy so text stays readable
    const g = cx.createLinearGradient(0, 0, W, 0);
    g.addColorStop(0, "rgba(15,14,12,.92)"); g.addColorStop(0.55, "rgba(15,14,12,.55)"); g.addColorStop(1, "rgba(15,14,12,.35)");
    cx.fillStyle = g; cx.fillRect(0, 0, W, H);
    requestAnimationFrame(draw);
  }
  size(); addEventListener("resize", size);
  addEventListener("pointermove", e => { const b = cv.getBoundingClientRect(); mx = e.clientX - b.left; my = e.clientY - b.top; }, { passive: true });
  if (reduce) { for (let i = 0; i < 30; i++) stepTrail(); running = true; draw(); running = false; }
  else {
    for (let i = 0; i < 12; i++) stepTrail();
    setInterval(() => running && stepTrail(), 420);
    new IntersectionObserver(([e]) => { const was = running; running = e.isIntersecting && !document.hidden; if (running && !was) draw(); }).observe(cv);
    document.addEventListener("visibilitychange", () => { const was = running; running = !document.hidden; if (running && !was) draw(); });
    draw();
  }

  /* headline word */
  const words = ["day", "agents", "Mac", "server", "week"];
  const sw = $("#swap"); let wi = 0;
  if (!reduce) setInterval(() => {
    sw.classList.add("out");
    setTimeout(() => { wi = (wi + 1) % words.length; sw.textContent = words[wi]; sw.classList.remove("out"); }, 260);
  }, 2400);

  /* live mock: press Scan, computers report in, the day fills up */
  const mock = $("#mock"), scanBtn = $("#mockScan"), line = $("#scanline"), head1 = $("#mHead"), gal = $("#mGallery"), bar = $$("#mBar i");
  const ITEMS = [
    { n: "launch-cut-v6.mp4", k: "0:12", who: "cx", hue: "#3B4A63", art: "film" },
    { n: "banner-37.png", k: "1500×500", who: "cl", hue: "#5A3D30", art: "banner" },
    { n: "Lanternly-0.4.0.apk", k: "v0.4.0", who: "cl", hue: "#2F3B2E", art: "apk" },
    { n: "screen-home.png", k: "shot", who: "you", hue: "#4A4031", art: "shot" },
    { n: "poster-12.png", k: "poster", who: "gm", hue: "#25403E", art: "poster" },
    { n: "handbook.pdf", k: "9 p", who: "you", hue: "#3A3631", art: "doc" },
    { n: "og-image.png", k: "social", who: "cx", hue: "#2E3550", art: "banner" },
    { n: "demo-clip.mp4", k: "0:24", who: "cl", hue: "#4D3328", art: "film" },
  ];
  const COL = { you: "#E3C08D", cl: "#D9896A", cx: "#8FB3FF", gm: "#7FD1C7" };
  const STORIES = [
    "A launch film, a banner and 14 commits",
    "Two APKs and a poster before lunch",
    "Codex cut the film; you shipped the build",
  ];
  let si = 0, busy = false;
  function art(it) {
    const s = { film: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><path d="M16 10l9 5-9 5z" fill="#EDE8E0" opacity=".85"/></svg>`,
      banner: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><rect x="5" y="11" width="22" height="3" rx="1" fill="#EDE8E0" opacity=".8"/><rect x="5" y="16" width="14" height="2" rx="1" fill="#E3C08D"/></svg>`,
      apk: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><rect x="14" y="6" width="12" height="18" rx="2" fill="none" stroke="#7BD88F" stroke-width="1.4"/></svg>`,
      shot: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><rect x="6" y="6" width="28" height="18" rx="2" fill="#171513"/><rect x="9" y="9" width="10" height="2" fill="#E3C08D"/><rect x="9" y="13" width="20" height="1.5" fill="#9A938A"/></svg>`,
      poster: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><rect x="13" y="4" width="14" height="22" rx="1" fill="#171513"/><circle cx="20" cy="12" r="4" fill="#7FD1C7"/></svg>`,
      doc: `<svg class="art" viewBox="0 0 40 30"><rect width="40" height="30" fill="${it.hue}"/><rect x="14" y="5" width="12" height="20" rx="1" fill="#EDE8E0" opacity=".85"/><rect x="16" y="9" width="8" height="1.5" fill="#3A3631"/><rect x="16" y="12" width="8" height="1.5" fill="#3A3631"/></svg>` };
    return s[it.art];
  }
  function count(el, to, ms = 700) {
    const from = +el.textContent || 0, t0 = performance.now();
    const tick = now => { const p = Math.min(1, (now - t0) / ms); el.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - p, 3))); if (p < 1) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }
  function typeOut(text) {
    head1.textContent = "";
    if (reduce) { head1.textContent = text; return; }
    let i = 0; const caret = document.createElement("span"); caret.className = "caret";
    const t = setInterval(() => { head1.textContent = text.slice(0, ++i); head1.appendChild(caret); if (i >= text.length) { clearInterval(t); setTimeout(() => caret.remove(), 900); } }, 34);
  }
  function scan() {
    if (busy) return; busy = true;
    scanBtn.classList.add("busy"); scanBtn.querySelector("span").textContent = "Scanning…";
    line.classList.add("on"); $$(".dev", line).forEach(d => d.classList.remove("done"));
    gal.innerHTML = ""; head1.textContent = "Scanning 2 computers…";
    $$("[data-count]", mock).forEach(b => (b.textContent = "0")); bar.forEach(b => (b.style.width = "0"));
    const mac = $('[data-n="mac"]'), srv = $('[data-n="srv"]');
    count(mac, 1300, 900); count(srv, 52000, 1300);
    setTimeout(() => $$(".dev", line)[0].classList.add("done"), 1000);
    setTimeout(() => $$(".dev", line)[1].classList.add("done"), 1400);
    const pick = ITEMS.slice().sort(() => Math.random() - 0.5).slice(0, 8);
    pick.forEach((it, k) => setTimeout(() => {
      const d = document.createElement("div"); d.className = "tile";
      d.innerHTML = art(it) + `<b>${it.k}</b><i style="background:${COL[it.who]}"></i>`;
      d.title = it.n; gal.appendChild(d);
    }, 1500 + k * 170));
    setTimeout(() => {
      const made = pick.length, commits = 9 + ((Math.random() * 12) | 0), sess = 3 + ((Math.random() * 4) | 0);
      count($('[data-count="mMade"]'), made); count($('[data-count="mCommits"]'), commits); count($('[data-count="mSessions"]'), sess);
      $("#dMade").textContent = `+${made - 2} vs yesterday`; $("#dCommits").textContent = `+${commits - 6}`; $("#dSessions").textContent = `+${sess - 1}`;
      const w = { you: 0, cl: 0, cx: 0, gm: 0 }; pick.forEach(p => w[p.who]++);
      ["you", "cl", "cx", "gm"].forEach((k, i) => (bar[i].style.width = (w[k] / made) * 100 + "%"));
      typeOut(STORIES[si++ % STORIES.length]);
      scanBtn.classList.remove("busy"); scanBtn.querySelector("span").textContent = "Scan";
      setTimeout(() => line.classList.remove("on"), 1600);
      busy = false;
    }, 1500 + pick.length * 170 + 200);
  }
  scanBtn.addEventListener("click", scan);
  let auto;
  const loop = () => { clearInterval(auto); auto = setInterval(() => !document.hidden && scan(), 9000); };
  new IntersectionObserver(([e]) => { if (e.isIntersecting) { if (!auto) { setTimeout(scan, 700); loop(); } } else { clearInterval(auto); auto = null; } }).observe(mock);
  if (!reduce && matchMedia("(hover:hover)").matches) {
    mock.addEventListener("pointermove", e => { const b = mock.getBoundingClientRect(); mock.style.setProperty("--ry", ((e.clientX - b.left) / b.width - 0.5) * 6 + "deg"); mock.style.setProperty("--rx", -((e.clientY - b.top) / b.height - 0.5) * 5 + "deg"); });
    mock.addEventListener("pointerleave", () => { mock.style.setProperty("--ry", "0deg"); mock.style.setProperty("--rx", "0deg"); });
  }

  /* stats count up */
  const sio = new IntersectionObserver(es => es.forEach(e => {
    if (!e.isIntersecting) return; sio.unobserve(e.target);
    const b = e.target, to = +b.dataset.to, dec = +(b.dataset.dec || 0), t0 = performance.now();
    const tick = now => { const p = reduce ? 1 : Math.min(1, (now - t0) / 1100); b.textContent = (to * (1 - Math.pow(1 - p, 3))).toFixed(dec); if (p < 1) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }), { threshold: 0.6 });
  $$(".stats b").forEach(b => sio.observe(b));

  /* feature cards: tilt + spotlight */
  if (!reduce && matchMedia("(hover:hover)").matches) $$(".card").forEach(c => {
    c.addEventListener("pointermove", e => {
      const b = c.getBoundingClientRect(), x = (e.clientX - b.left) / b.width, y = (e.clientY - b.top) / b.height;
      c.style.setProperty("--mx", x * 100 + "%"); c.style.setProperty("--my", y * 100 + "%");
      c.style.setProperty("--ry", (x - 0.5) * 6 + "deg"); c.style.setProperty("--rx", -(y - 0.5) * 6 + "deg");
    });
    c.addEventListener("pointerleave", () => { c.style.setProperty("--rx", "0deg"); c.style.setProperty("--ry", "0deg"); });
  });

  /* screenshot tabs */
  const ALT = {
    today: "The Today page: a one-line headline, a short story per project, stat tiles against yesterday and the 7-day average, the who-made-it bar and a 24-hour activity chart.",
    calendar: "The Calendar page: streak tiles, a year heatmap in five shades of sand and a 12-week bar chart of artefacts by kind.",
    library: "The Library page: a filterable grid of every video, image, app and document, with kind, size and who-made-it badges.",
    projects: "The Projects page: each project with a 30-day sparkline, last activity and totals.",
    agents: "The Agents page: coding-agent sessions by day with their project, title and files written, and 30-day totals per agent.",
    computers: "The Computers page: each computer's status, last scan, folders and a Scan now button.",
  };
  const shot = $("#shot");
  $$(".tabs button").forEach(b => b.addEventListener("click", () => {
    $$(".tabs button").forEach(x => x.setAttribute("aria-selected", x === b));
    shot.classList.add("fade");
    setTimeout(() => { shot.src = `assets/shots/${b.dataset.shot}.webp`; shot.alt = ALT[b.dataset.shot]; }, 180);
    shot.onload = () => shot.classList.remove("fade");
  }));

  /* copy buttons (clipboard API with a textarea fallback) */
  $$(".copy").forEach(btn => btn.addEventListener("click", async () => {
    const text = btn.parentElement.querySelector("code").textContent;
    try { await navigator.clipboard.writeText(text); }
    catch { const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); }
    btn.textContent = "Copied"; btn.classList.add("ok");
    setTimeout(() => { btn.textContent = "Copy"; btn.classList.remove("ok"); }, 1400);
  }));

  /* reveal on scroll */
  const rv = $$(".features .card, .stats > div, .facts > div, .steps li, .node, h2, .kicker, .frame");
  rv.forEach(el => el.classList.add("reveal"));
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: 0.15 });
  rv.forEach((el, i) => { el.style.transitionDelay = (i % 3) * 70 + "ms"; io.observe(el); });
})();
