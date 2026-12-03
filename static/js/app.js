const API = '/api';
const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || '';
const state = { crops: [], nutrients: [], sources: [], imageCache: {}, activeView: 'catalog' };
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = (value = '') => String(value).replace(/[&<>"']/g, ch => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[ch]));

// Storage may be disabled in private browsing or restrictive browser settings.
function storageGet(storageName, key) {
  try { return window[storageName].getItem(key); } catch (_) { return null; }
}
function storageSet(storageName, key, value) {
  try { window[storageName].setItem(key, value); } catch (_) { /* UI still works without storage. */ }
}

async function getJSON(url, options = {}) {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(url, { ...options, signal: options.signal || controller.signal });
    const contentType = response.headers.get('content-type') || '';
    let data = {};
    if (contentType.includes('application/json')) data = await response.json();
    else if (!response.ok) data = { error: `استجابة الخادم غير متوقعة (${response.status})` };
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    if (!contentType.includes('application/json')) throw new Error('الخادم لم يُرجع بيانات JSON. تأكد من تشغيل app.py وليس فتح ملف HTML مباشرة.');
    return data;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('انتهت مهلة الاتصال بالخادم. تأكد من تشغيل الموسوعة.');
    if (error instanceof TypeError) throw new Error('تعذر الاتصال بالخادم المحلي. شغّل run.bat ثم افتح http://127.0.0.1:5000');
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}

function toast(message) {
  const element = $('#toast');
  if (!element) return;
  element.textContent = message;
  element.classList.add('show');
  clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => element.classList.remove('show'), 2800);
}

function showApiError(message) {
  const banner = $('#apiError');
  const detail = $('#apiErrorText');
  if (detail) detail.textContent = message;
  if (banner) banner.classList.remove('hidden');
  const grid = $('#cropGrid');
  if (grid) grid.innerHTML = '<div class="empty-state"><div>🌱</div><h3>تعذر تحميل بيانات النباتات</h3><p>الواجهة تعمل، لكن الاتصال بقاعدة البيانات غير متاح الآن.</p><button id="retryLoadGrid" class="btn-primary" type="button">إعادة المحاولة</button></div>';
  $('#retryLoadGrid')?.addEventListener('click', initializeData, { once: true });
}
function clearApiError() { $('#apiError')?.classList.add('hidden'); }

function makeWikiUrl(title) {
  return `https://en.wikipedia.org/wiki/${encodeURIComponent(String(title || 'Plant').replaceAll(' ', '_'))}`;
}

async function getWikiThumbnail(title) {
  if (!title) return null;
  if (Object.prototype.hasOwnProperty.call(state.imageCache, title)) return state.imageCache[title];
  const saved = storageGet('sessionStorage', 'wikiimg:' + title);
  if (saved !== null) {
    state.imageCache[title] = saved === 'null' ? null : saved;
    return state.imageCache[title];
  }
  try {
    const url = `https://en.wikipedia.org/w/api.php?action=query&titles=${encodeURIComponent(title)}&prop=pageimages&format=json&pithumbsize=720&origin=*`;
    const data = await getJSON(url);
    const pages = Object.values(data?.query?.pages || {});
    const image = pages.find(page => page.thumbnail?.source)?.thumbnail?.source || null;
    state.imageCache[title] = image;
    storageSet('sessionStorage', 'wikiimg:' + title, image || 'null');
    return image;
  } catch (_) {
    state.imageCache[title] = null;
    return null;
  }
}

async function hydrateImages(root = document) {
  const images = $$('img[data-wiki], img[data-local-image]', root)
    .filter(img => img.dataset.loaded !== '1' && (img.dataset.wiki || img.dataset.localImage));
  await Promise.all(images.map(async image => {
    image.dataset.loaded = '1';
    const fallback = image.parentElement?.querySelector('.plant-fallback');
    const show = () => { image.classList.remove('hidden'); fallback?.classList.add('hidden'); };
    const hide = () => { image.classList.add('hidden'); fallback?.classList.remove('hidden'); };
    if (image.dataset.localImage) {
      image.onload = show;
      image.onerror = hide;
      image.src = image.dataset.localImage;
      if (image.complete && image.naturalWidth > 0) show();
      return;
    }
    const source = await getWikiThumbnail(image.dataset.wiki);
    if (!source) return;
    image.onload = show;
    image.onerror = hide;
    image.src = source;
    if (image.complete && image.naturalWidth > 0) show();
  }));
}

function cropCard(crop) {
  const summary = crop.soil || crop.planting || '';
  const localImage = crop.image_path ? `/api/crop-images/${encodeURIComponent(crop.id)}` : '';
  const imageCredit = localImage
    ? '<span class="photo-credit">صورة أضافتها الإدارة</span>'
    : `<a class="photo-credit" href="${makeWikiUrl(crop.wiki || 'Plant')}" target="_blank" rel="noopener" onclick="event.stopPropagation()">مصدر الصورة ↗</a>`;
  return `<article class="crop-card" data-id="${esc(crop.id)}" tabindex="0" role="button" aria-label="عرض معلومات ${esc(crop.ar)}">
    <div class="crop-photo"><div class="plant-fallback" aria-hidden="true">🌱</div><img data-wiki="${esc(crop.wiki || '')}" data-local-image="${esc(localImage)}" alt="صورة ${esc(crop.ar)} (${esc(crop.scientific)})" class="hidden" loading="lazy">${imageCredit}</div>
    <div class="crop-content"><div class="crop-topline"><span class="group-tag">${esc(crop.group)}</span><span class="ph-tag">pH ${crop.ph_min ?? '—'}–${crop.ph_max ?? '—'}</span></div>
      <h3>${esc(crop.ar)}</h3><div class="crop-fr">${esc(crop.fr || '')}</div><div class="crop-scientific">${esc(crop.scientific)}</div>
      <p class="crop-summary">${esc(summary.slice(0, 105))}${summary.length > 105 ? '…' : ''}</p>
      <div class="card-bottom"><span>عرض البطاقة ←</span><small>${esc(crop.season || '').slice(0, 28)}</small></div>
    </div></article>`;
}

function currentFilters() {
  const params = new URLSearchParams();
  const query = $('#searchInput')?.value.trim() || '';
  const group = $('#groupFilter')?.value || '';
  const season = $('#seasonFilter')?.value || '';
  const nutrient = $('#nutrientFilter')?.value || '';
  const ph = $('#phFilter')?.value || '';
  if (query) params.set('q', query);
  if (group) params.set('group', group);
  if (season) params.set('season', season);
  if (nutrient) params.set('nutrient', nutrient);
  if (ph) params.set('ph', ph);
  return params;
}

async function loadCrops() {
  const grid = $('#cropGrid');
  if (!grid) return;
  grid.setAttribute('aria-busy', 'true');
  try {
    const result = await getJSON(`${API}/crops?${currentFilters()}`);
    state.crops = Array.isArray(result.items) ? result.items : [];
    grid.innerHTML = state.crops.map(cropCard).join('');
    $('#resultsCount').textContent = `${result.count ?? state.crops.length} نتيجة`;
    $('#emptyState').classList.toggle('hidden', state.crops.length !== 0);
    clearApiError();
    void hydrateImages(grid);
  } catch (error) {
    showApiError(error.message);
  } finally {
    grid.setAttribute('aria-busy', 'false');
  }
}

function debounce(callback, wait = 250) {
  let timer;
  return (...args) => { clearTimeout(timer); timer = window.setTimeout(() => callback(...args), wait); };
}

function renderNutrients() {
  $('#nutrientGrid').innerHTML = state.nutrients.map(nutrient => `
    <article class="nutrient-card"><div class="nutrient-symbol">${esc(nutrient.symbol)}</div><div><h3>${esc(nutrient.name)}</h3><span class="nutrient-class">${esc(nutrient.class)} • ${esc(nutrient.mobility)}</span><p>${esc(nutrient.visual)}</p></div>
      ${nutrient.image_path ? `<img class="nutrient-photo" src="/api/nutrient-images/${encodeURIComponent(nutrient.symbol)}" alt="أعراض نقص ${esc(nutrient.name)}" loading="lazy">` : ''}
      <details><summary>كيف أتحقق؟ وما الذي يجب الحذر منه؟</summary><p><strong>التحقق:</strong> ${esc(nutrient.verify)}</p><p><strong>تنبيه:</strong> ${esc(nutrient.caution)}</p></details>
    </article>`).join('');
}

function renderSources() {
  $('#sourcesList').innerHTML = state.sources.map(source => `<article class="source-card"><span class="source-org">${esc(source.organization)}</span><h3>${esc(source.title)}</h3><p>${esc(source.note)}</p><a href="${esc(source.url)}" target="_blank" rel="noopener">فتح المصدر الأصلي ↗</a></article>`).join('');
}

function detailSection(title, body) {
  return `<section class="detail-section"><h3>${title}</h3><p>${esc(body || 'لم تضاف بيانات لهذا الحقل بعد.')}</p></section>`;
}

async function openCrop(id) {
  try {
    const crop = await getJSON(`${API}/crops/${encodeURIComponent(id)}`);
    const image = crop.image_path
      ? `/api/crop-images/${encodeURIComponent(crop.id)}`
      : await getWikiThumbnail(crop.wiki);
    const imageMarkup = image
      ? `<img src="${esc(image)}" alt="صورة ${esc(crop.ar)}" onerror="this.onerror=null;this.src='/static/images/plant-placeholder.svg'">`
      : '<img src="/static/images/plant-placeholder.svg" alt="رسم توضيحي بديل للنبات">';
    const sourceLinks = (crop.sources || []).map(source => `<a href="${esc(source.url)}" target="_blank" rel="noopener">${esc(source.organization)}: ${esc(source.title)} ↗</a>`).join('');
    $('#modalContent').innerHTML = `
      <div class="detail-hero">${imageMarkup}<div class="detail-title"><h2 id="modalTitle">${esc(crop.ar)}</h2><p>${esc(crop.fr)} • <i>${esc(crop.scientific)}</i></p></div></div>
      <div class="detail-body"><div class="detail-meta"><span>${esc(crop.group)}</span><span>pH ${crop.ph_min ?? '—'} إلى ${crop.ph_max ?? '—'}</span><span>الزراعة في الجزائر</span></div>
        ${detailSection('🌱 التربة المناسبة', crop.soil)}${detailSection('🧑‍🌾 طريقة الزراعة والإكثار', crop.planting)}${detailSection('🗓️ مواسم الزراعة', crop.season)}${detailSection('🧪 التغذية والأسمدة', crop.nutrition)}${detailSection('💧 السقي', crop.irrigation)}${detailSection('🔎 أعراض يجب مراقبتها', crop.symptoms)}${detailSection('🌾 الأصناف والأنماط', crop.varieties)}${detailSection('🧺 الحصاد', crop.harvest)}
        <section class="detail-section"><h3>📚 المراجع المرتبطة</h3><div class="detail-sources">${sourceLinks || '<span>لا توجد مراجع مرتبطة مباشرة بهذا السجل بعد.</span>'}</div><p class="image-license-note">صورة النبات عند توفرها تجلب من صفحة ويكيبيديا المرتبطة بالاسم؛ تحقق من ترخيص الصورة وشروط إعادة استخدامها قبل النشر.</p></section>
      </div>`;
    $('#cropModal').classList.remove('hidden');
    document.body.style.overflow = 'hidden';
  } catch (error) {
    toast('تعذر فتح بطاقة النبات: ' + error.message);
  }
}

function showView(name) {
  const views = { catalog: '#catalogView', diagnosis: '#diagnosisView', sources: '#sourcesView', add: '#addView' };
  if (!views[name]) return;
  state.activeView = name;
  Object.entries(views).forEach(([key, selector]) => $(selector).classList.toggle('hidden', key !== name));
  $$('.nav-link').forEach(button => button.classList.toggle('active', button.dataset.view === name));
  if (name === 'catalog') void loadCrops();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function submitCrop(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form).entries());
  for (const key of ['ph_min', 'ph_max']) data[key] = data[key] === '' ? null : Number(data[key]);
  const message = $('#formMessage');
  message.textContent = 'جارٍ الحفظ…';
  try {
    await getJSON(`${API}/crops`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken },
      body: JSON.stringify(data)
    });
    message.textContent = 'تمت إضافة النبات بنجاح إلى قاعدة البيانات.';
    form.reset();
    toast('تم حفظ النبات.');
    await loadCrops();
  } catch (error) {
    message.textContent = 'لم يتم الحفظ: ' + error.message;
  }
}

function bindEvents() {
  $('#searchInput').addEventListener('input', debounce(loadCrops, 260));
  ['groupFilter', 'seasonFilter', 'nutrientFilter', 'phFilter'].forEach(id => $('#' + id).addEventListener('change', loadCrops));
  $('#resetFilters').addEventListener('click', () => {
    ['searchInput', 'groupFilter', 'seasonFilter', 'nutrientFilter', 'phFilter'].forEach(id => { $('#' + id).value = ''; });
    void loadCrops();
  });
  $$('.nav-link').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
  $$('[data-jump]').forEach(button => button.addEventListener('click', () => showView(button.dataset.jump)));
  $('#cropGrid').addEventListener('click', event => {
    const card = event.target.closest('.crop-card');
    if (card && !event.target.closest('.photo-credit')) void openCrop(card.dataset.id);
  });
  $('#cropGrid').addEventListener('keydown', event => {
    if ((event.key === 'Enter' || event.key === ' ') && event.target.classList.contains('crop-card')) {
      event.preventDefault(); void openCrop(event.target.dataset.id);
    }
  });
  $('#closeModal').addEventListener('click', closeModal);
  $('#cropModal').addEventListener('click', event => { if (event.target === $('#cropModal')) closeModal(); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') closeModal(); });
  const addCropForm = $('#addCropForm');
  if (addCropForm) addCropForm.addEventListener('submit', submitCrop);
  $('#themeToggle').addEventListener('click', () => {
    document.body.classList.toggle('dark');
    const dark = document.body.classList.contains('dark');
    storageSet('localStorage', 'agri-dark', dark ? '1' : '0');
    $('#themeToggle').textContent = dark ? '☀' : '☾';
  });
  $('#retryLoad')?.addEventListener('click', initializeData);
}

async function initializeData() {
  try {
    const [groupsResult, nutrientsResult, sourcesResult, cropsResult] = await Promise.all([
      getJSON(`${API}/groups`), getJSON(`${API}/nutrients`), getJSON(`${API}/sources`), getJSON(`${API}/crops`)
    ]);
    state.nutrients = nutrientsResult.items || [];
    state.sources = sourcesResult.items || [];
    $('#groupFilter').innerHTML = '<option value="">كل المجموعات</option>' + (groupsResult.items || []).map(group => `<option value="${esc(group)}">${esc(group)}</option>`).join('');
    $('#cropCount').textContent = cropsResult.count ?? (cropsResult.items || []).length;
    $('#nutrientCount').textContent = state.nutrients.length;
    $('#sourceCount').textContent = state.sources.length;
    renderNutrients();
    renderSources();
    state.crops = Array.isArray(cropsResult.items) ? cropsResult.items : [];
    $('#cropGrid').innerHTML = state.crops.map(cropCard).join('');
    $('#resultsCount').textContent = `${cropsResult.count ?? state.crops.length} نتيجة`;
    $('#emptyState').classList.toggle('hidden', state.crops.length !== 0);
    void hydrateImages($('#cropGrid'));
    clearApiError();
  } catch (error) {
    showApiError(error.message);
    toast('تعذر الاتصال بقاعدة البيانات.');
  }
}

function closeModal() {
  $('#cropModal').classList.add('hidden');
  document.body.style.overflow = '';
}

function init() {
  bindEvents();
  if (storageGet('localStorage', 'agri-dark') === '1') {
    document.body.classList.add('dark');
    $('#themeToggle').textContent = '☀';
  }
  void initializeData();
}

document.addEventListener('DOMContentLoaded', init, { once: true });
