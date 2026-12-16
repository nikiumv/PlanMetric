const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => Number(n || 0).toLocaleString('ru-RU', {minimumFractionDigits:2, maximumFractionDigits:2});

const pages = ['index','upload','processing','results','check','library','projects'];
const names = ['Главная','Загрузка чертежа','Обработка чертежа','Экспликация и площади','Проверка чертежа','Библиотека','Мои проекты'];
const page = document.body.dataset.page;
const paths = [
  'M3 10L12 3 21 10V21H15V14H9V21H3Z',
  'M12 16V3M7 8L12 3 17 8M3 14V21H21V14',
  'M5 3H15L20 8V21H5ZM15 3V8H20M8 13H17M8 17H15',
  'M3 4H21V20H3ZM3 10H21M9 4V20M3 15H21',
  'M12 3L21 7V13Q20 19 12 22Q4 19 3 13V7ZM7 12L11 16 17 9',
  'M3 4H7V21H3ZM10 4H14V21H10ZM16 5L20 4 24 20 20 21Z',
  'M3 6H10L12 9H21V21H3Z'
];
const icon = i => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[i]}"/></svg>`;
const link = (i, t, cl='btn') => `<a class="${cl}" href="${pages[i]}.html">${t||names[i]}</a>`;
const head = (k, t, s, b='') => `<header><div class="eyebrow">${k}</div><div class="row spread"><h1>${t}</h1>${b}</div><p>${s}</p></header>`;
const stat = (t, v, c='') => `<div class="panel stat ${c}"><small>${t}</small><strong>${v}</strong></div>`;
const steps = n => `<div class="steps">${['Загрузка файла','Обработка','Результаты'].map((t,i)=>`<span class="circle ${i===n?'active':i<n?'done':''}">${i<n?'✓':'0'+(i+1)}</span><b>${t}</b>${i<2?'<i></i>':''}`).join('')}</div>`;

const getCookie = name => {
  const m = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/([.$?*|{}()[\]\\/+^])/g, '\\$1') + '=([^;]*)'));
  return m ? decodeURIComponent(m[1]) : '';
};
const csrfToken = () => document.querySelector('meta[name="csrf-token"]')?.content || getCookie('csrftoken');
const apiFetch = (url, opts={}) => {
  const headers = Object.assign({'X-CSRFToken': csrfToken()}, opts.headers || {});
  return fetch(url, Object.assign({}, opts, {headers, credentials:'same-origin'}));
};
const getIdFromUrl = () => {
  const p = new URLSearchParams(location.search);
  return p.get('id') || sessionStorage.getItem('pm-current-id');
};
const sum = r => (r || []).reduce((s, x) => s + Number(x.area || 0), 0);

const toast = message => {
  document.querySelector('.toast')?.remove();
  const el = document.createElement('div');
  el.className = 'toast';
  el.setAttribute('role', 'status');
  el.textContent = message;
  document.body.append(el);
  setTimeout(() => el.remove(), 3000);
};

$('body').insertAdjacentHTML('afterbegin', `<aside>
  <div class="logo"><img src="/static/assets/logo.svg" alt="PlanMetric"></div>
  <small style="margin-top:16px">ARCHITECTURAL WORKSPACE</small>
  <hr>
  <small>РАБОЧАЯ ОБЛАСТЬ</small>
  <nav>${[0,1,3,4,5,6].map(i => `<a class="${page===pages[i]||page==='processing'&&i===1?'active':''}" href="${pages[i]}.html">${icon(i)}${names[i]}</a>`).join('')}</nav>
  <footer><hr>ФОРМАТЫ ФАЙЛОВ<div class="tags"><b>DWG</b><b>DXF</b><b>XLSX</b></div>DWG / DXF — загрузка<br>XLSX / CSV — экспорт<br><br>PlanMetric</footer>
</aside>`);

const main = $('main');
let selectedFile = null;

const drop = (home=false) => `<div class="drop" id="drop">${icon(home?1:2)}<h3>${home?'Загрузите ваш чертёж':'Перетащите чертёж сюда'}</h3><p class="muted">${home?'Перетащите файл DWG или DXF':'или выберите файл на компьютере'}</p><button id="choose" type="button">Выбрать файл</button><input id="file" type="file" accept=".dwg,.dxf" hidden><br><small id="filename">Поддерживаемые форматы: DWG, DXF</small></div>`;

function wireDrop(home) {
  function pick(f) {
    if (!f) return;
    if (!/\.(dwg|dxf)$/i.test(f.name)) {
      $('#filename').textContent = 'Выберите DWG или DXF';
      return;
    }
    selectedFile = f;
    $('#filename').textContent = f.name;
        if (home) {
      $('#filename').textContent = f.name + ' — загрузка…';
           const fd = new FormData();
      fd.append('file', f);
      fd.append('units', 'mm');
      fd.append('mode', 'rooms');
      apiFetch('/api/projects/', { method: 'POST', body: fd })
        .then(res => res.json().then(d => ({ ok: res.ok, d })))
        .then(({ ok, d }) => {
          if (!ok) throw new Error(d.error || 'Ошибка загрузки');
          sessionStorage.setItem('pm-current-id', d.id);
          location.href = `processing.html?id=${d.id}`;
        })
        .catch(e => {
          $('#filename').textContent = e.message;
          toast('Ошибка: ' + e.message);
        });
    } else {
      update();
    }
  }
  $('#choose').onclick = () => $('#file').click();
  $('#file').onchange = e => pick(e.target.files[0]);
  $('#drop').ondragover = e => { e.preventDefault(); $('#drop').classList.add('over'); };
  $('#drop').ondragleave = () => $('#drop').classList.remove('over');
  $('#drop').ondrop = e => { e.preventDefault(); $('#drop').classList.remove('over'); pick(e.dataTransfer.files[0]); };
}

function update() {
  if ($('#start')) $('#start').disabled = !(selectedFile && $('#units').value);
}

function initMascot() {
  const mascot = document.querySelector('.cat,.happy-cat');
  if (!mascot) return;
  let i = 0;
  const phrases = mascot.src.includes('metric-sad')
    ? ['Мур… жду чертёж.','Давай начнём новый проект!','Я готов помочь с площадями.']
    : ['Мур! Отличная работа!','Экспликация готова к экспорту.','Сохрани проект, чтобы вернуться к нему.'];
  const note = document.querySelector('.cat-note');
  const talk = () => {
    if (note) note.textContent = phrases[i++ % phrases.length];
    mascot.classList.add('responding');
    setTimeout(() => mascot.classList.remove('responding'), 700);
  };
  mascot.onclick = talk;
  mascot.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); talk(); } };
}

if (page === 'index') {
  main.innerHTML = head('АРХИТЕКТУРНЫЙ ИНСТРУМЕНТ','От чертежа – к точным данным','Автоматический расчёт площадей архитектурных объектов.')
    + `<div class="panel grid two">${drop(true)}<div class="art hero-art"><img src="/static/assets/contour.png" alt="План виллы Савой"></div></div>
       <section class="section"><h2>Инструменты</h2><div class="grid three">${[['Расчёт площадей','Автоматический расчёт площадей замкнутых контуров.',1],['Экспликация','Таблица объектов по слоям и экспорт результатов.',3],['Библиотека','Примеры чертежей и готовых экспликаций.',5]].map((a,i)=>`<a href="${pages[a[2]]}.html" class="panel tool ${i===1?'sand':'green'}" style="text-decoration:none;color:inherit">${icon(a[2])}<h3>${a[0]}</h3><p>${a[1]}</p><div style="text-align:right">→</div></a>`).join('')}</div></section>
       <section class="section"><div class="row spread"><h2>Последние проекты</h2><a href="projects.html">Все проекты →</a></div><div class="panel row spread" id="latest-project"><div><b>Загрузка…</b></div></div></section>`;
  wireDrop(true);
  apiFetch('/api/projects/').then(r => r.json()).then(data => {
    const list = data.projects || [];
    const el = $('#latest-project');
    if (!list.length) {
      el.innerHTML = `<div><b>У вас пока нет проектов</b><p class="muted">Загрузите первый чертёж, чтобы начать работу.</p></div>${link(1,'Загрузить чертёж','btn outline')}`;
    } else {
      const p = list[0];
      el.innerHTML = `<div><b>${esc(p.name)}</b><p class="muted">Объектов: ${p.rows_count}, статус: ${esc(p.status)}</p></div><div class="row">${link(6,'Открыть архив','btn outline')} <a class="btn" href="results.html?id=${p.id}">Результаты →</a></div>`;
    }
  }).catch(() => { $('#latest-project').innerHTML = `<div><b>Не удалось загрузить проекты</b></div>`; });
}

if (page === 'upload') {
  main.innerHTML = head('РАБОТА С ЧЕРТЕЖАМИ','Загрузка чертежа','Добавьте файл для автоматического расчёта площадей.')
    + steps(0)
    + `<div class="grid two"><div class="panel"><h3>Выберите файл</h3>${drop()}<p class="notice">ⓘ После загрузки проверьте единицы измерения чертежа.</p></div>
       <div class="panel green"><h3>Подготовка чертежа</h3><div class="art prep-art"><img src="/static/assets/contour.png" alt="План"></div><hr><p>✓ Используйте замкнутые контуры</p><p>✓ Проверьте единицы измерения</p><p>✓ Организуйте объекты по слоям</p></div></div>
      <section class="section"><h2>Параметры обработки</h2><div class="panel grid three">
       <div><label for="units">Единицы исходного чертежа</label><select id="units"><option value="">Выберите единицы измерения</option><option value="mm">Миллиметры</option><option value="cm">Сантиметры</option><option value="m">Метры</option></select></div>
       <div><label for="mode">Режим расчёта</label><select id="mode">
         <option value="rooms">Площади помещений</option>
         <option value="wall_hatches">Площади штриховок стен</option>
       </select></div>
       <div><label>Единицы результата</label><input value="Квадратные метры (м²)" readonly></div></div></section>
       <div class="row spread section"><small id="status">Выберите файл и единицы измерения.</small><button id="start" disabled>Начать обработку →</button></div>`;
  wireDrop(false);
  $('#units').onchange = update;
  if (sessionStorage.getItem('pm-pending-name')) {
    $('#filename').textContent = 'Выберите повторно: ' + sessionStorage.getItem('pm-pending-name');
    sessionStorage.removeItem('pm-pending-name');
  }
  $('#start').onclick = async () => {
    if (!selectedFile || !$('#units').value) return;
    const btn = $('#start');
    btn.disabled = true;
    $('#status').textContent = 'Загрузка файла на сервер…';
        const fd = new FormData();
    fd.append('file', selectedFile);
    fd.append('units', $('#units').value);
    fd.append('mode', $('#mode') ? $('#mode').value : 'rooms');
    try {
      const res = await apiFetch('/api/projects/', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Ошибка загрузки');
      sessionStorage.setItem('pm-current-id', data.id);
      location.href = `processing.html?id=${data.id}`;
    } catch (e) {
      btn.disabled = false;
      $('#status').textContent = 'Ошибка: ' + e.message;
      toast('Ошибка: ' + e.message);
    }
  };
}

if (page === 'processing') {
  const id = getIdFromUrl();
  main.innerHTML = head('РАБОТА С ЧЕРТЕЖАМИ','Обработка чертежа','Проверяем геометрию и рассчитываем площади.')
    + steps(1)
    + `<div class="panel green center section"><img class="cat happy-cat" src="/static/assets/metric-results.svg" alt="Метрий"><p class="notice">МЕТРИЙ · ГЛАВНЫЙ АРХИТЕКТОР</p><h2 id="proc-title">Идёт обработка…</h2><p class="cat-note" id="proc-note">Проверяю контуры и считаю площади.</p><div class="ring" id="proc-ring">0%</div><p class="muted" id="proc-status">Ожидание сервера…</p><div class="empty-actions" id="proc-actions"></div></div>`;
  initMascot();
  const updateUI = p => {
    const pct = Math.max(0, Math.min(100, Number(p.progress || 0)));
    $('#proc-ring').textContent = pct + '%';
    if (p.status === 'queued') {
      $('#proc-title').textContent = 'В очереди…';
      $('#proc-status').textContent = 'Задача создана, ожидает обработки';
    } else if (p.status === 'processing') {
      $('#proc-title').textContent = 'Идёт обработка…';
      $('#proc-status').textContent = `Прогресс: ${pct}%`;
    } else if (p.status === 'completed') {
      $('#proc-title').textContent = 'Расчёт завершён!';
      $('#proc-status').textContent = 'Переходим к результатам…';
      sessionStorage.setItem('pm-current-id', p.id);
      setTimeout(() => { location.href = `results.html?id=${p.id}`; }, 600);
    } else if (p.status === 'failed') {
      $('#proc-title').textContent = 'Ошибка обработки';
      $('#proc-status').textContent = p.error || 'Не удалось обработать файл';
      $('#proc-actions').innerHTML = `<a class="btn" href="upload.html">Загрузить другой файл</a>`;
    }
  };
  if (!id) {
    $('#proc-title').textContent = 'Нет активной задачи';
    $('#proc-status').textContent = 'Загрузите чертёж, чтобы начать.';
    $('#proc-actions').innerHTML = `<a class="btn" href="upload.html">Загрузить чертёж</a>`;
  } else {
    let stopped = false;
    const poll = async () => {
      if (stopped) return;
      try {
        const res = await apiFetch(`/api/projects/${id}/`);
        if (!res.ok) throw new Error('Проект не найден');
        const p = await res.json();
        updateUI(p);
        if (p.status === 'completed' || p.status === 'failed') {
          stopped = true;
          return;
        }
      } catch (e) {
        $('#proc-status').textContent = e.message;
      }
      setTimeout(poll, 800);
    };
    poll();
  }
}

const emptyState = () => {
  const title = names[pages.indexOf(page)];
  main.innerHTML = head(page==='check'?'КОНТРОЛЬ ГЕОМЕТРИИ':page==='results'?'РЕЗУЛЬТАТЫ АНАЛИЗА':'РАБОТА С ЧЕРТЕЖАМИ', title, 'Загрузите чертёж, чтобы начать работу.')
    + `<div class="panel green center section empty-state"><img class="cat" tabindex="0" role="button" aria-label="Поговорить с Метрием" src="/static/assets/metric-sad.svg" alt="Грустный Метрий"><p class="notice">МЕТРИЙ · ГЛАВНЫЙ АРХИТЕКТОР</p><h2>${page==='check'?'Пока нечего проверять':page==='results'?'Пока нет результатов':'Ожидаем чертёж'}</h2><p class="cat-note" aria-live="polite">Мне пока нечего проверять. Загрузи чертёж, и начнём работу!</p><div class="empty-actions">${link(1,'Загрузить чертёж')}</div></div>`;
  initMascot();
};

async function loadProjectDetail(id) {
  const res = await apiFetch(`/api/projects/${id}/`);
  if (!res.ok) throw new Error('Проект не найден');
  return res.json();
}

function renderResults(p) {
  const r = p.rows || [];
  const issuesCount = (p.issues || []).length;
  const totalArea = (p.area !== undefined && p.area !== null) ? Number(p.area) : sum(r);
  const modeLabel = p.mode === 'wall_hatches' ? 'Штриховки стен' : 'Помещения';

  main.innerHTML = head(
    'РЕЗУЛЬТАТЫ АНАЛИЗА',
    'Экспликация и площади',
    'Проект: ' + esc(p.name) + ' · Режим: ' + modeLabel,
    '<button id="export">↓ Экспорт в Excel (XLSX)</button>'
  ) + `<div class="grid four">${stat('Сумма площадей', fmt(totalArea) + ' м²', 'dark')}${stat('Рассчитано объектов', r.length)}${stat('Обработано слоёв', new Set(r.map(x => x.layer)).size)}${stat('Статус обработки', 'Завершено', 'green')}</div>
       <div class="grid section result-grid"><div class="panel green center"><small>PLANMETRIC ASSISTANT</small><img class="happy-cat" tabindex="0" role="button" aria-label="Поговорить с Метрием" style="width:100%;margin:24px 0" src="/static/assets/metric-results.svg" alt="Метрий"><small>МЕТРИЙ · ГЛАВНЫЙ АРХИТЕКТОР</small><h2>Расчёт завершён!</h2><p class="cat-note" aria-live="polite">Ваша экспликация готова.</p></div>
       <div class="panel"><h3>Таблица экспликации</h3><div class="filters"><input id="search" placeholder="Поиск по номеру, названию или слою"><select id="layer"><option value="">Все слои</option>${[...new Set(r.map(x => x.layer))].map(x => `<option>${esc(x)}</option>`).join('')}</select></div>
       <div class="tablewrap"><table><thead><tr><th>№</th><th>Номер</th><th>Наименование</th><th>Тип объекта</th><th>Слой</th><th id="sort" tabindex="0" style="cursor:pointer">Площадь, м² ↕</th></tr></thead><tbody id="rows"></tbody></table></div><hr><div class="row spread"><b>Сумма площадей (все)</b><b>${fmt(totalArea)} м²</b></div></div></div>
       <div class="panel green row spread section"><div><b>Обработка завершена</b><p class="muted">Сумма контуров может отличаться от площади здания.</p>${issuesCount ? `<p class="error">Обнаружено проблемных объектов: ${issuesCount}. <a href="check.html?id=${p.id}">Открыть проверку чертежа →</a></p>` : ''}</div>${link(4, 'Проверить чертёж →', 'btn outline')}</div>
       <div class="row spread section">${link(1, '← Загрузить новый файл', 'btn outline')}<button id="save">Сохранить проект</button></div>`;

  let sort = 0;
  function render() {
    const q = $('#search').value.toLowerCase();
    const l = $('#layer').value;
    let rr = r.filter(x =>
      (!l || x.layer === l) &&
      [x.number, x.name, x.type, x.layer].join(' ').toLowerCase().includes(q)
    );
    if (sort) rr = [...rr].sort((a, b) => sort * (a.area - b.area));

    $('#rows').innerHTML = rr.map((x, i) =>
      `<tr><td>${i + 1}</td><td>${esc(x.number ?? '—')}</td><td>${esc(x.name)}</td><td>${esc(x.type)}</td><td>${esc(x.layer)}</td><td>${fmt(x.area)}</td></tr>`
    ).join('') || '<tr><td colspan="6">Нет объектов</td></tr>';
  }

  $('#search').oninput = render;
  $('#layer').onchange = render;
  $('#sort').onclick = () => { sort = sort === 1 ? -1 : 1; render(); };
  $('#sort').onkeydown = e => { if (e.key === 'Enter') $('#sort').click(); };
  $('#export').onclick = () => { window.location.href = `/api/projects/${p.id}/export/`; };
  $('#save').onclick = () => toast('Проект уже сохранён на сервере');
  render();
  initMascot();
}

function renderCheck(p) {
  const rows = p.rows || [], issues = p.issues || [];
  const n = rows.length + issues.length;
  const percent = n ? Math.round(rows.length / n * 100) : 0;

  main.innerHTML = head(
    'КОНТРОЛЬ ГЕОМЕТРИИ',
    'Проверка чертежа',
    'Проверьте геометрические объекты перед расчётом площадей.'
  ) + `<div class="grid three">${stat('Проверено объектов', n, 'dark')}${stat('Готовы к расчёту', rows.length, 'green')}${stat('Требуют внимания', issues.length, 'warn')}</div>
       <div class="panel section"><h3>Результаты проверки</h3><div class="row"><div class="ring">${percent}%</div><div><b>${rows.length} из ${n} объектов готовы к расчёту</b><p>Проверка ограничена поддерживаемыми геометрическими объектами.</p></div></div></div>
       <div class="panel section"><h3>Объекты, требующие внимания</h3>
       <div class="tablewrap"><table><thead><tr><th>Объект / координаты</th><th>Тип объекта</th><th>Слой</th><th>Причина</th></tr></thead><tbody>${issues.map(x => `<tr><td>${esc(x.name)}</td><td>${esc(x.type)}</td><td>${esc(x.layer)}</td><td class="error">${esc(x.reason)}</td></tr>`).join('') || '<tr><td colspan="4">Проблемных объектов нет</td></tr>'}</tbody></table></div>
       <div class="panel warn section"><b>Рекомендация</b><p>Замкните указанные полилинии в CAD-программе и загрузите файл повторно.</p></div></div>
       <div class="row spread section">${link(1, 'Загрузить новый файл', 'btn outline')}<a class="btn" href="results.html?id=${p.id}">Перейти к экспликации →</a></div>`;

  initMascot();
}

if (page === 'results' || page === 'check') {
  const id = getIdFromUrl();
  if (!id) emptyState();
  else loadProjectDetail(id).then(p => {
    if (page === 'results') renderResults(p);
    else renderCheck(p);
  }).catch(() => emptyState());
}

const collection = [['Вилла Савой','Ле Корбюзье'],['Дом над водопадом','Фрэнк Ллойд Райт'],['Дом Фарнсуорт','Мис ван дер Роэ'],['Вилла Тугендхат','Мис ван дер Роэ'],['Стеклянный дом','Филип Джонсон'],['Дом Кауфмана','Атрибуция уточняется'],['Вилла Ротонда','Атрибуция уточняется'],['Дом Шрёдер','Геррит Ритвелд'],['Вилла Майреа','Алвар Аалто']];

if (page === 'library') {
  main.innerHTML = head('АРХИТЕКТУРНАЯ КОЛЛЕКЦИЯ','Библиотека','Изучайте архитектурные планы и готовьте экспликации.')
    + `<div class="filters"><input id="search" placeholder="Поиск по названию или архитектору"><select id="architect"><option value="">Все архитекторы</option>${[...new Set(collection.map(x=>x[1]))].map(x=>`<option>${x}</option>`).join('')}</select></div>
       <p class="notice" id="count"></p><div class="grid three library" id="cards"></div>
       <dialog id="modal"><div class="row spread"><h3 id="title"></h3><button class="outline" id="close">Закрыть ×</button></div><img id="drawing" alt="Архитектурный план"><p class="row" style="gap:8px;flex-wrap:wrap">
  <a id="pdf" target="_blank" class="btn">Открыть PDF</a>
  <a id="dxf" class="btn outline" download>Скачать DXF</a>
  <a id="dwg" class="btn outline" download>Скачать DWG</a>
</p></dialog>`;
  function render() {
    let q = $('#search').value.toLowerCase(), a = $('#architect').value;
    let c = collection.map((x,i) => ({x,i})).filter(({x}) => x.join(' ').toLowerCase().includes(q) && (!a || x[1] === a));
    $('#count').textContent = 'КОЛЛЕКЦИЯ · ' + c.length + ' ЧЕРТЕЖЕЙ';
    $('#cards').innerHTML = c.map(({x,i}) => `<article class="panel"><div class="art"><img src="/static/assets/thumb${i}.png" alt="${x[0]}"></div><h3>${x[0]}</h3><small>${x[1]}</small><button data-drawing="${i}">Открыть чертёж →</button></article>`).join('');
    document.querySelectorAll('[data-drawing]').forEach(b => b.onclick = () => {
      let i = +b.dataset.drawing;
      $('#title').textContent = collection[i][0];
      $('#drawing').src = `/static/assets/thumb${i}.png`;
      $('#pdf').href = `/static/assets/drawing${i}.pdf`;
      $('#dxf').href = `/static/assets/drawing${i}.dxf`;
$('#dwg').href = `/static/assets/drawing${i}.dwg`;
      $('#modal').showModal();
    });
    document.querySelectorAll('.library .art').forEach(el => el.onclick = () => el.parentElement.querySelector('button').click());
  }
  $('#close').onclick = () => $('#modal').close();
  $('#modal').onclick = e => { if (e.target === $('#modal')) $('#modal').close(); };
  $('#search').oninput = render;
  $('#architect').onchange = render;
  render();
}

if (page === 'projects') {
  main.innerHTML = head('АРХИВ ПРОЕКТОВ','Мои проекты','Управляйте сохранёнными чертежами и результатами расчётов.', link(1,'＋ Новый проект'))
    + `<div id="stats" class="grid three"></div>
       <div class="panel section"><h3>Сохранённые проекты</h3><div class="filters"><input id="search" placeholder="Поиск по названию файла"><select id="order"><option value="new">Сначала новые</option><option value="old">Сначала старые</option></select></div>
       <div class="tablewrap"><table><thead><tr><th>Название файла</th><th>Дата</th><th>Объекты</th><th>Сумма, м²</th><th>Действия</th></tr></thead><tbody id="rows"></tbody></table></div><p class="notice" id="count"></p></div>
       <div class="panel green section"><b>Ваши результаты в одном месте</b><p>Откройте сохранённую экспликацию или экспортируйте её повторно.</p></div>`;
  let projects = [];
  async function load() {
    const res = await apiFetch('/api/projects/');
    const data = await res.json();
    projects = data.projects || [];
    render();
  }
  function render() {
    let q = $('#search').value.toLowerCase();
    let list = projects.filter(p => p.name.toLowerCase().includes(q));
    if ($('#order').value === 'old') list = [...list].reverse();
    $('#stats').innerHTML = stat('Сохранено проектов', projects.length, 'dark')
      + stat('Рассчитано объектов', projects.reduce((s,p) => s + (p.rows_count || 0), 0))
      + stat('Последняя загрузка', projects.length ? new Date(projects[0].created_at).toLocaleDateString('ru-RU') : '—', 'green');
    $('#rows').innerHTML = list.map(p => `<tr><td>${esc(p.name)}</td><td>${new Date(p.created_at).toLocaleDateString('ru-RU')}</td><td>${p.rows_count || 0}</td><td>${fmt(p.area)}</td><td><a class="btn" href="results.html?id=${p.id}">Открыть</a> <a class="btn outline" href="/api/projects/${p.id}/export/">XLSX</a> <button class="outline" data-delete="${p.id}" aria-label="Удалить">×</button></td></tr>`).join('') || '<tr><td colspan="5">Нет сохранённых проектов</td></tr>';
    $('#count').textContent = `Показано ${list.length} из ${projects.length} проектов`;
    document.querySelectorAll('[data-delete]').forEach(b => b.onclick = async () => {
      if (!confirm('Удалить проект?')) return;
      const id = b.dataset.delete;
      await apiFetch(`/api/projects/${id}/`, { method: 'DELETE' });
      projects = projects.filter(p => String(p.id) !== String(id));
      render();
      toast('Проект удалён');
    });
  }
  $('#search').oninput = render;
  $('#order').onchange = render;
  load().catch(() => { $('#rows').innerHTML = '<tr><td colspan="5">Ошибка загрузки проектов</td></tr>'; });
}