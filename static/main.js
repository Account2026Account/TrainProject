import * as THREE from 'three';

const $ = id => document.getElementById(id);
const TIME = 4, SCALE = 0.04, MAX = 100, S = 5.5;

const INFO = {
  obstacle: 'Разд. 2.6 (предлагаемое усиление). Камеры, радар, тепловизор и ИИ находят объект. Сначала предупреждение машинисту, без реакции: снижение скорости, затем торможение.',
  bridge: 'Разд. 2.5 и 2.8. Акселерометры → усилитель → сбор данных → анализ. Автоматика только обнаруживает. Решение принимает диспетчер и передаёт команду на поезд.',
  fog: 'Разд. 2.6. Плохая видимость сокращает время на реакцию человека. Радар сохраняет работоспособность.',
  thermal: 'Разд. 2.6. Тепловизор выделяет тёплые объекты: людей и животных. Входит в предлагаемую систему обнаружения препятствий.',
  traction: 'Разд. 2.10. Тяговая сеть питает поезд. Её отключение не обесточивает автоматику.',
  input: 'Разд. 2.10. При пропадании основного ввода критичные устройства питаются от ИБП с батареей.',
  link: 'Разд. 2.9. Каналы связи резервируются, происходит переход на резервный маршрут.',
  double: 'Разд. 2.2. Два восьмивагонных состава объединяются в один из 16 вагонов.',
  service: 'Разд. 2.3 и 2.9 (табл. 4). Технологическое окно: поезд ждёт на станции, участок закрыт, плиту меняют без разрушения основания.',
  camera: 'Переключение вида: сбоку, из кабины, сверху.'
};

const renderer = new THREE.WebGLRenderer({ canvas: $('scene'), antialias: true });
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
scene.background = new THREE.Color(0x07142a);
scene.fog = new THREE.Fog(0x07142a, 60, 420);
scene.add(new THREE.HemisphereLight(0xbfe6ff, 0x1a2a1a, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.5);
sun.position.set(20, 40, 10);
scene.add(sun);

function box(w, h, d, color, x = 0, y = 0, z = 0, parent = scene) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d),
    new THREE.MeshStandardMaterial({ color, metalness: .3, roughness: .5 }));
  m.position.set(x, y, z);
  parent.add(m);
  return m;
}
function group(visible = false) {
  const g = new THREE.Group();
  g.visible = visible;
  scene.add(g);
  return g;
}

box(600, 1, 1000, 0x0d2a22, 0, -2, -350);
box(7, .6, 1000, 0x39424f, 0, -1, -350);
[-1, 1].forEach(s => box(.2, .25, 1000, 0xcfd8e3, s * 1.1, -.2, -350));
box(.05, .05, 1000, 0xffc233, 0, 6, -350);
const slabs = Array.from({ length: 70 }, () => box(4.2, .3, S - .25, 0x8b96a5, 0, -.5, 0));

const scenery = Array.from({ length: 30 }, (_, i) => {
  const g = group(true);
  box(.25, 9, .25, 0x7f93a8, -5, 3, 0, g);
  box(5, .15, .15, 0x7f93a8, -2.6, 7, 0, g);
  [-8, 8].forEach(x => box(.15, 1.6, 14, 0x1fd6ff, x, -.5, 0, g));
  const tree = new THREE.Mesh(new THREE.ConeGeometry(2, 7, 7),
    new THREE.MeshStandardMaterial({ color: 0x1d6b4a }));
  tree.position.set((i % 2 ? 1 : -1) * (15 + Math.random() * 25), 2, 0);
  g.add(tree);
  if (i === 15) box(60, .8, 6, 0x687482, 0, 11, 0, g); // путепровод: дорога в другом уровне
  return g;
});

const train = group(true), cars = [];
for (let i = 0; i < 16; i++) {
  const c = new THREE.Group(), z = i * 8.4;
  box(3, 2.6, 8, 0xeef4fa, 0, 1.5, z, c);
  box(3.05, .7, 7, 0x10243d, 0, 2, z, c);
  box(3.08, .2, 8, 0xd8263c, 0, .9, z, c);
  c.visible = i < 8;
  train.add(c);
  cars.push(c);
}
const nose = new THREE.Mesh(new THREE.SphereGeometry(1.5, 32, 16),
  new THREE.MeshStandardMaterial({ color: 0xeef4fa }));
nose.scale.set(1, .87, 3);
nose.position.set(0, 1.5, -4);
train.add(nose);

const deer = group();
box(1.2, 1.2, 2.2, 0x9a623a, 0, 1.2, 0, deer);
box(.7, .8, .8, 0x9a623a, 0, 2.3, -1.2, deer);
[[-.4, -.8], [.4, -.8], [-.4, .8], [.4, .8]].forEach(p => box(.25, 1.2, .25, 0x6d4428, p[0], .2, p[1], deer));

const bridge = group();
for (let z = -40; z <= 40; z += 10) {
  [-6, 6].forEach(x => box(.6, 9, .6, 0x5d7590, x, 3, z, bridge));
  box(12.6, .6, .6, 0x5d7590, 0, 7.5, z, bridge);
}
const lamps = [-6, 6].map(x => box(1, 1, 1, 0x35f28a, x, 8.4, 40, bridge));

const work = group(); // бригада и замена плиты
box(4.2, .3, 5.25, 0xffc233, 0, 2.5, -8, work);
box(.3, 6, .3, 0xff8a1f, 6, 2, -8, work);
box(6.5, .3, .3, 0xff8a1f, 3, 5, -8, work);
box(.08, 2.3, .08, 0xdddddd, 0, 3.8, -8, work);
[[-3.5, -5], [3.5, -11], [-3.5, -12]].forEach(([x, z]) => {
  box(.7, 1.7, .5, 0xff8a1f, x, .6, z, work);
  box(.5, .5, .5, 0xffe0bd, x, 1.8, z, work);
});
[-2.8, 2.8].forEach(x => box(.5, .5, .5, 0x2890ff, x, .4, 2, work));

const st = { v: MAX, pos: 0, offset: 0, braking: false, slow: false, threat: null,
  traction: true, input: true, battery: 100, link: true, service: false,
  cars: 8, score: 0, cam: 0, thermal: false, fog: false };
let audio;

function log(text) {
  const li = document.createElement('li');
  li.textContent = `${new Date().toLocaleTimeString('ru')} — ${text}`;
  $('log').prepend(li);
  while ($('log').children.length > 8) $('log').lastChild.remove();
}
function say(text) {
  $('alert').textContent = text;
  $('alert').style.display = text ? 'block' : 'none';
}
function beep() {
  if (!audio) return;
  const o = audio.createOscillator(), g = audio.createGain();
  o.frequency.value = 880; g.gain.value = .05;
  o.connect(g).connect(audio.destination);
  o.start(); o.stop(audio.currentTime + .15);
}
function spawn(type) {
  if (st.threat) return say('Сначала завершите текущий сценарий');
  if (st.service || st.v < 95) return say('Дождитесь штатной скорости');
  st.threat = { type, d: type === 'deer' ? 9000 : 14000, t: 0, level: 0, step: 0, next: 0, inspect: 0 };
  (type === 'deer' ? deer : bridge).visible = true;
  say(type === 'deer' ? '' : 'Впереди мост. Следите за акселерометром');
}
function brake(source) {
  if (st.braking || st.service) return;
  st.braking = true;
  log(`Торможение: ${source}`);
}

const STEPS = ['Сравнить показания датчиков', 'Связаться с машинистом', 'Отправить команду торможения'];
const DONE = ['Диспетчер: несколько датчиков подтверждают вибрацию',
  'Диспетчер передал предупреждение. Машинист не отвечает',
  'Команда отправлена по защищённому каналу'];
function dispatch(who) {
  const th = st.threat;
  if (!th || th.type !== 'bridge' || th.level < 2 || th.step > 2 || st.braking) return;
  log(`${DONE[th.step]} (${who})`);
  th.step++;
  th.next = th.t + (th.step === 3 ? 1 : 3);
}
$('disp').onclick = () => dispatch('вы');

function endService() {
  st.service = work.visible = false;
  train.visible = true;
  log('Плита заменена, паспорт обновлён, участок открыт');
  say('Поезд отправляется со станции');
  setTimeout(() => say(''), 3000);
}
function resume() {
  if (st.service) return endService();
  const th = st.threat;
  if (st.braking && st.v > 0) return say('Сначала дождитесь полной остановки');
  if (th) {
    if (!th.inspect) {
      th.inspect = th.t + 4;
      say(th.type === 'deer' ? 'Осмотр пути…' : 'Визуальное и инструментальное обследование моста…');
    }
    return;
  }
  st.braking = false;
  say('');
}

const actions = {
  obstacle: () => spawn('deer'),
  bridge: () => spawn('bridge'),
  fog: () => { st.fog = !st.fog; },
  thermal: () => { st.thermal = !st.thermal; },
  traction: () => { st.traction = !st.traction; log(`Тяговая сеть ${st.traction ? 'включена' : 'отключена'}`); },
  input: () => { st.input = !st.input; log(st.input ? 'Основной ввод восстановлен' : 'Автоматика перешла на ИБП'); },
  link: () => { st.link = !st.link; log(st.link ? 'Основной канал восстановлен' : 'Переход на резервный канал связи'); },
  double: () => {
    if (st.threat) return say('Сначала завершите сценарий');
    st.cars = st.cars === 8 ? 16 : 8;
    cars.forEach((c, i) => c.visible = i < st.cars);
    log(`Демонстрация состава: ${st.cars} вагонов`);
  },
  service: () => {
    if (st.service) return;
    if (st.threat) return say('Сначала завершите сценарий');
    st.service = work.visible = true;
    st.v = 0; st.braking = st.slow = false; train.visible = false;
    log('Технологическое окно: поезд ожидает на станции, участок закрыт');
    say('🔧 Замена плиты. По окончании нажмите «Продолжить движение»');
  },
  camera: () => { st.cam = (st.cam + 1) % 3; }
};
document.querySelectorAll('[data-act]').forEach(b => b.onclick = () => {
  $('info').textContent = INFO[b.dataset.act];
  actions[b.dataset.act]();
  b.blur();
});
$('brake').onclick = () => brake('машинист');
$('go').onclick = resume;
addEventListener('keydown', e => { if (e.code === 'Space') { e.preventDefault(); brake('машинист'); } });
$('startBtn').onclick = () => { $('start').style.display = 'none'; audio = new AudioContext(); log('Смена начата'); };
$('closePassport').onclick = () => $('passport').style.display = 'none';

const ray = new THREE.Raycaster();
$('scene').onclick = async e => {
  ray.setFromCamera(new THREE.Vector2(e.clientX / innerWidth * 2 - 1, -e.clientY / innerHeight * 2 + 1), camera);
  const hit = ray.intersectObjects(slabs)[0];
  if (!hit) return;
  try {
    const data = await (await fetch(`/api/plate/${hit.object.userData.n}`)).json();
    $('passportData').innerHTML = Object.entries(data).map(([k, v]) => `<div><b>${k}:</b> ${v}</div>`).join('');
    $('passport').style.display = 'block';
  } catch { say('Нет связи с базой паспортов'); }
};

for (let i = 0; i < 10; i++) $('blocks').appendChild(document.createElement('span'));

function clearThreat() {
  deer.visible = bridge.visible = false;
  st.threat = null;
  st.slow = false;
}

function update(dt) {
  st.battery = st.input ? Math.min(100, st.battery + dt * 3) : Math.max(0, st.battery - dt);
  if (st.service) return;
  const sim = dt * TIME;
  if (st.braking) st.v = Math.max(0, st.v - .9 * sim);
  else if (st.slow) st.v = Math.max(0, st.v - .3 * sim);
  else if (!st.traction) st.v = Math.max(0, st.v - .25 * sim);
  else st.v = Math.min(MAX, st.v + .7 * sim);
  const step = st.v * sim;
  st.pos += step;
  st.offset += st.v * dt * .6;

  const th = st.threat;
  if (!th) return;
  th.d -= step; th.t += dt;

  if (th.inspect) {
    if (th.t >= th.inspect) {
      log('Обследование завершено, движение разрешено');
      clearThreat(); st.braking = false; say('');
    }
    return;
  }
  if (st.braking && st.v === 0) {
    if (!th.stopped) {
      th.stopped = true; st.score += 100;
      say(`✅ Поезд остановлен за ${Math.round(th.d)} м до ${th.type === 'deer' ? 'объекта' : 'моста'}. Нажмите «Продолжить» для обследования`);
    }
    return;
  }

  if (th.type === 'deer') {
    if (!th.level) { th.level = 2; log('Система обнаружения: объект на пути'); }
    if (!st.braking) {
      if (th.t < 4) say(`⚠ ОБЪЕКТ НА ПУТИ! Машинист, тормозите: ${(4 - th.t).toFixed(1)} с`);
      else if (th.t < 6) {
        if (!st.slow) { st.slow = true; log('Нет реакции: разрешённая скорость снижена'); }
        say('Нет реакции машиниста. Снижение скорости');
      } else { brake('автоматика системы обнаружения'); say('Автоматическое торможение'); }
    }
  } else {
    const level = th.t < 3 ? 0 : th.t < 6 ? 1 : 2;
    if (level !== th.level) {
      th.level = level; th.next = th.t + 3;
      log(level === 1 ? 'Вибрация выше фона: предупреждение' : 'Критический порог: сигнал диспетчеру');
    }
    if (level === 2 && !st.braking) {
      if (th.t >= th.next) {
        if (th.step < 3) dispatch('дежурный диспетчер');
        else { brake('бортовая система по команде диспетчера'); say('Команда принята и подтверждена. Поезд тормозит'); }
      }
      if (!st.braking) say(th.step < 3
        ? `🚨 КРИТИЧЕСКАЯ ВИБРАЦИЯ! Шаг диспетчера ${th.step + 1} из 3. Без вас через ${Math.max(0, th.next - th.t).toFixed(1)} с`
        : 'Ожидание подтверждения от поезда…');
    }
  }
  if (th.d <= 0) {
    st.score -= 100; log('Сценарий провален');
    say('❌ Поезд не остановлен вовремя');
    clearThreat(); st.braking = true;
  }
}

function drawPanels(time) {
  const th = st.threat;
  const r = $('radar').getContext('2d');
  r.clearRect(0, 0, 220, 220);
  r.strokeStyle = '#1fd6ff66';
  [35, 70, 105].forEach(a => { r.beginPath(); r.arc(110, 110, a, 0, 7); r.stroke(); });
  r.beginPath(); r.moveTo(110, 110);
  r.lineTo(110 + Math.cos(time * 3) * 105, 110 + Math.sin(time * 3) * 105); r.stroke();
  if (th?.type === 'deer') {
    r.fillStyle = '#ff3b4e'; r.beginPath();
    r.arc(110, 110 - Math.max(0, th.d) / 9000 * 100, 6, 0, 7); r.fill();
  }
  const g = $('graph').getContext('2d');
  const level = th?.type === 'bridge' ? th.level : 0;
  g.clearRect(0, 0, 220, 80);
  g.strokeStyle = ['#35f28a', '#ffc233', '#ff3b4e'][level];
  g.beginPath();
  for (let x = 0; x < 220; x += 2) g.lineTo(x, 40 + Math.sin(x * .25 + time * 18) * [3, 18, 36][level] * (.5 + Math.random() * .5));
  g.stroke();
  lamps.forEach(l => l.material.color.set(g.strokeStyle));
}

let last = performance.now(), hud = 0, sound = 0;
function loop(now) {
  const dt = Math.min((now - last) / 1000, .05), time = now / 1000;
  last = now;
  if ($('start').style.display === 'none') update(dt);
  const th = st.threat;

  const shift = st.offset % S, first = Math.floor(st.offset / S);
  slabs.forEach((s, i) => { s.position.z = 60 - i * S + shift; s.userData.n = first + i + 1; });
  scenery.forEach((g, i) => g.position.z = 60 - ((i * 14 - st.offset) % 420 + 420) % 420);
  if (th) (th.type === 'deer' ? deer : bridge).position.z = -th.d * SCALE - 8;
  bridge.position.x = th?.type === 'bridge' && !th.inspect ? Math.sin(time * 40) * .12 * th.level : 0;

  const bg = st.thermal ? 0x12002b : st.fog ? 0x8794a3 : 0x07142a;
  scene.background.set(bg); scene.fog.color.set(bg);
  scene.fog.near = st.fog ? 10 : 60;
  scene.fog.far = st.fog ? 100 : 420;
  deer.children.forEach(m => {
    m.material.emissive.set(st.thermal ? 0xff6a00 : 0x000000);
    if (m.material.fog === st.thermal) { m.material.fog = !st.thermal; m.material.needsUpdate = true; }
  });

  const views = [[14, 10, 20, 0, 0, -15], [0, 4.2, -9, 0, 2, -60], [0, 55, 30, 0, 0, -40]];
  const c = views[st.cam];
  camera.position.lerp(new THREE.Vector3(c[0], c[1], c[2]), .08);
  camera.lookAt(c[3], c[4], c[5]);
  train.visible = !st.service && st.cam !== 1;

  const mode = st.service ? 'service'
    : (th && !th.inspect && th.level === 2) || st.battery === 0 ? 'alarm'
    : (th && th.level === 1) || !st.input || !st.traction || !st.link ? 'warning' : 'normal';
  $('mode').className = mode;
  $('mode').textContent = { normal: 'НОРМА', warning: 'ПРЕДУПРЕЖДЕНИЕ', alarm: 'АВАРИЯ', service: 'ОБСЛУЖИВАНИЕ' }[mode];
  if (mode === 'alarm' && !st.braking && time - sound > .6) { beep(); sound = time; }

  const ask = th?.type === 'bridge' && th.level === 2 && th.step < 3 && !st.braking;
  $('disp').style.display = ask ? 'block' : 'none';
  if (ask) $('disp').textContent = `ДИСПЕТЧЕР: ${STEPS[th.step]}`;

  if (time - hud > .08) {
    hud = time;
    $('speed').textContent = Math.round(st.v * 3.6);
    $('km').textContent = (st.pos / 1000).toFixed(1);
    $('dist').textContent = th && th.d > 0 ? `${Math.round(th.d)} м` : '—';
    $('score').textContent = st.score;
    $('power').innerHTML = `Тяга: ${st.traction ? '🟢 25 кВ' : '🔴 отключена'}<br>
      Автоматика: ${st.input ? '🟢 основной ввод' : st.battery > 0 ? '🟡 ИБП' : '🔴 нет питания'}<br>
      ИБП (условно): ${Math.round(st.battery)}%<br>
      Связь: ${st.link ? '🟢 основная' : '🟡 резервная'}`;
    $('axles').textContent = `СЧЁТ ОСЕЙ: участки по 2 км (условно). Поезд: ${st.cars} вагонов, ${st.cars * 4} осей (при 4 на вагон)`;
    const head = Math.floor(st.pos / 2000), tail = Math.floor(Math.max(0, st.pos - st.cars * 25) / 2000);
    [...$('blocks').children].forEach((b, i) => {
      const n = Math.floor(head / 10) * 10 + i;
      b.textContent = `У-${n + 1}`;
      b.className = st.service ? (n === head ? 'work' : '') : n === head || n === tail ? 'busy' : '';
    });
    drawPanels(time);
  }
  renderer.render(scene, camera);
  requestAnimationFrame(loop);
}

function resize() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);
resize();
requestAnimationFrame(loop);