const zh = document.documentElement.lang === 'zh-CN';
const details = document.querySelector('aside details');
if (details) {
  const wide = matchMedia('(min-width: 861px)');
  const expand = () => { details.open = wide.matches; };
  wide.addEventListener('change', expand);
  expand();
}

const scene = document.querySelector('.scene');
if (scene) {
  const play = document.querySelector('#play');
  const range = document.querySelector('figure input');
  const output = document.querySelector('figure output');
  let timer;
  function show(frame) {
    const index = frame - 1;
    scene.style.backgroundPosition = (index % 4) * 100 / 3 + '% ' + Math.floor(index / 4) * 20 + '%';
    range.value = frame;
    output.value = String(frame).padStart(2, '0') + ' / 24';
  }
  function run(active) {
    clearInterval(timer);
    timer = active ? setInterval(() => show(Number(range.value) % 24 + 1), 80) : null;
    play.textContent = active ? 'Ⅱ' : '▶';
    play.setAttribute('aria-label', active ? (zh ? '暂停' : 'Pause') : (zh ? '播放' : 'Play'));
  }
  play.hidden = range.hidden = output.hidden = false;
  play.onclick = () => run(!timer);
  range.oninput = () => { run(false); show(Number(range.value)); };
  run(!matchMedia('(prefers-reduced-motion: reduce)').matches);
}
for (const link of document.querySelectorAll('article a[href*="/assets/"]')) {
  if (link.origin === location.origin) link.download = '';
}
if (navigator.clipboard) {
  document.querySelectorAll('pre').forEach(pre => {
    const button = document.createElement('button');
    const label = zh ? '复制' : 'Copy';
    button.className = 'copy';
    button.textContent = label;
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(pre.textContent.trimEnd());
        button.textContent = zh ? '已复制' : 'Copied';
      } catch {
        button.textContent = zh ? '请手动复制' : 'Select manually';
      }
      setTimeout(() => { button.textContent = label; }, 1800);
    };
    pre.before(button);
  });
}
