const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || '';
const $ = (selector, root = document) => root.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[char]));
const dashboardState = { fields: [], plants: [], crops: [], activePlant: '' };

async function api(url, options = {}) {
  const headers = { 'X-CSRF-Token': csrfToken, ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await fetch(url, { credentials: 'same-origin', ...options, headers });
  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : {};
  if (!response.ok) throw new Error(data.error || `تعذر تنفيذ الطلب (${response.status}).`);
  return data;
}

function toast(message) {
  const element = $('#toast');
  if (!element) return;
  element.textContent = message;
  element.classList.add('show');
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => element.classList.remove('show'), 3200);
}

function reportError(error) {
  const notice = $('#farmNotice');
  notice.textContent = error.message || 'تعذر تحميل البيانات. أعد المحاولة.';
  notice.classList.remove('hidden');
}

function reportSuccess(message) {
  $('#farmNotice')?.classList.add('hidden');
  toast(message);
}

function formObject(form) {
  return Object.fromEntries(new FormData(form).entries());
}

async function submitJsonForm(form, url, method, onSuccess) {
  try {
    await api(url, { method, body: JSON.stringify(formObject(form)) });
    form.reset();
    await onSuccess();
    reportSuccess('تم حفظ البيانات بنجاح.');
  } catch (error) {
    toast(error.message);
  }
}

function renderFields() {
  $('#fieldsList').innerHTML = dashboardState.fields.map(field => `
    <article class="farm-card farm-list-card">
      <div><h3>${esc(field.name)}</h3><p>${esc(field.location || 'الموقع غير محدد')} · ${field.area ?? '—'} ${field.area_unit === 'ha' ? 'هكتار' : 'م²'}</p>
      <small>التربة: ${esc(field.soil_type || '—')} · pH ${field.ph ?? '—'} · EC ${field.ec ?? '—'}</small></div>
      <div class="card-actions"><button type="button" class="reset-btn" data-edit-field="${field.id}">تعديل</button><button type="button" class="danger-btn" data-delete-field="${field.id}">حذف</button></div>
    </article>`).join('') || '<p class="muted">لم تضف حقولاً بعد.</p>';
  $('#farmFieldSelect').innerHTML = '<option value="">بدون حقل مرتبط</option>' +
    dashboardState.fields.map(field => `<option value="${field.id}">${esc(field.name)}</option>`).join('');
  $('#fieldImageSelect').innerHTML = dashboardState.fields.map(field =>
    `<option value="${field.id}">${esc(field.name)}</option>`
  ).join('') || '<option value="">أضف حقلاً أولاً</option>';
  if (dashboardState.fields.length) void loadFieldGallery();
}

function renderPlants() {
  const options = dashboardState.plants.map(plant =>
    `<option value="${plant.id}">${esc(plant.name)}${plant.variety ? ' — ' + esc(plant.variety) : ''}</option>`
  ).join('');
  $('#monitorPlantSelect').innerHTML = options || '<option value="">أضف نباتاً أولاً</option>';
  $('#reminderPlantSelect').innerHTML = '<option value="">بدون نبات محدد</option>' + options;
  $('#plantsList').innerHTML = dashboardState.plants.map(plant => `
    <article class="farm-card plant-farm-card">
      <div class="plant-farm-main"><span class="plant-avatar">🌿</span><div><h3>${esc(plant.name)}</h3>
      <p>${esc(plant.variety || 'الصنف غير محدد')} · ${esc(plant.growth_stage || 'مرحلة النمو غير محددة')}</p>
      <small>${esc(plant.health_status || 'متابعة')} · عدد النباتات: ${plant.plant_count ?? '—'} · الحقل: ${esc(plant.field_id ? (dashboardState.fields.find(field => field.id === plant.field_id)?.name || 'حقل') : 'غير مرتبط')}</small></div></div>
      <div class="card-actions"><button type="button" class="reset-btn" data-monitor-plant="${plant.id}">مراقبة</button><button type="button" class="reset-btn" data-edit-plant="${plant.id}">تعديل</button><button type="button" class="danger-btn" data-delete-plant="${plant.id}">حذف</button></div>
    </article>`).join('') || '<p class="muted">أضف نباتاً من الموسوعة للبدء.</p>';
  if (!dashboardState.activePlant && dashboardState.plants.length) dashboardState.activePlant = String(dashboardState.plants[0].id);
  if (dashboardState.activePlant && dashboardState.plants.some(p => String(p.id) === dashboardState.activePlant)) {
    $('#monitorPlantSelect').value = dashboardState.activePlant;
    void loadPlantMonitoring();
  }
}

async function loadFarmData() {
  const [summary, fields, plants] = await Promise.all([
    api('/api/farm/summary'), api('/api/fields'), api('/api/farm/plants')
  ]);
  $('#statFields').textContent = summary.fields;
  $('#statPlants').textContent = summary.plants;
  $('#statHealthy').textContent = summary.healthy;
  $('#statFollowUp').textContent = summary.follow_up;
  $('#statWatering').textContent = summary.watering;
  $('#statFertilization').textContent = summary.fertilization;
  const monitoringAlert = $('#monitorDueAlert');
  if (monitoringAlert) {
    monitoringAlert.textContent = summary.late_monitoring
      ? `يوجد ${summary.late_monitoring} نبات(ات) لم تُسجل لها ملاحظة خلال آخر 7 أيام.`
      : 'تسجيلات المراقبة حديثة.';
    monitoringAlert.classList.toggle('hidden', !summary.late_monitoring);
  }
  dashboardState.fields = fields.items;
  dashboardState.plants = plants.items;
  renderFields();
  renderPlants();
  await loadNotifications();
}

async function loadCropsIntoFarm() {
  const result = await api('/api/crops');
  dashboardState.crops = result.items || [];
  $('#farmCropSelect').innerHTML = '<option value="">اختر نباتاً</option>' +
    dashboardState.crops.map(crop => `<option value="${esc(crop.id)}">${esc(crop.ar)} — ${esc(crop.scientific)}</option>`).join('');
}

function fillFieldForm(field) {
  const form = $('#fieldForm');
  for (const [key, value] of Object.entries(field)) {
    const input = form.elements.namedItem(key);
    if (input) input.value = value ?? '';
  }
  $('#fieldSave').textContent = 'حفظ تعديلات الحقل';
  $('#fieldCancel').classList.remove('hidden');
  form.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

async function handleFarmListClick(event) {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.editField) {
    const field = dashboardState.fields.find(item => item.id === Number(button.dataset.editField));
    if (field) fillFieldForm(field);
  } else if (button.dataset.deleteField) {
    if (!window.confirm('حذف هذا الحقل؟ ستبقى النباتات الشخصية مع إزالة ارتباطها به.')) return;
    try {
      await api(`/api/fields/${button.dataset.deleteField}`, { method: 'DELETE' });
      await loadFarmData();
    } catch (error) { toast(error.message); }
  } else if (button.dataset.monitorPlant) {
    dashboardState.activePlant = button.dataset.monitorPlant;
    $('#monitorPlantSelect').value = dashboardState.activePlant;
    await loadPlantMonitoring();
    $('#observationForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } else if (button.dataset.deletePlant) {
    if (!window.confirm('حذف هذا النبات الشخصي وجميع سجلاته وصوره؟ لا يؤثر ذلك على الموسوعة العامة.')) return;
    try {
      await api(`/api/farm/plants/${button.dataset.deletePlant}`, { method: 'DELETE' });
      dashboardState.activePlant = '';
      await loadFarmData();
    } catch (error) { toast(error.message); }
  } else if (button.dataset.editPlant) {
    const plant = dashboardState.plants.find(item => item.id === Number(button.dataset.editPlant));
    if (!plant) return;
    const variety = window.prompt('الصنف:', plant.variety || '');
    if (variety === null) return;
    const notes = window.prompt('ملاحظات النبات:', plant.notes || '');
    if (notes === null) return;
    try {
      await api(`/api/farm/plants/${plant.id}`, {
        method: 'PUT',
        body: JSON.stringify({ variety, notes, field_id: plant.field_id, planted_at: plant.planted_at, plant_count: plant.plant_count, growth_stage: plant.growth_stage, health_status: plant.health_status, height: plant.height, leaf_count: plant.leaf_count })
      });
      await loadFarmData();
    } catch (error) { toast(error.message); }
  }
}

function drawGrowthChart(observations) {
  const canvas = $('#growthChart');
  const points = observations.filter(item => Number.isFinite(Number(item.height)) && item.height !== null)
    .slice().reverse();
  $('#chartEmpty').classList.toggle('hidden', points.length > 1);
  canvas.classList.toggle('hidden', points.length < 2);
  if (points.length < 2) return;
  const ratio = window.devicePixelRatio || 1;
  const width = Math.max(300, canvas.clientWidth);
  const height = 180;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  const values = points.map(item => Number(item.height));
  const minimum = Math.min(...values);
  const range = Math.max(1, Math.max(...values) - minimum);
  const coords = values.map((value, index) => ({
    x: 16 + index * (width - 32) / (values.length - 1),
    y: height - 24 - (value - minimum) * (height - 48) / range
  }));
  ctx.strokeStyle = '#438cf5';
  ctx.lineWidth = 3;
  ctx.beginPath();
  coords.forEach((point, index) => index ? ctx.lineTo(point.x, point.y) : ctx.moveTo(point.x, point.y));
  ctx.stroke();
  ctx.fillStyle = '#4eaf8b';
  coords.forEach(point => {
    ctx.beginPath();
    ctx.arc(point.x, point.y, 4, 0, Math.PI * 2);
    ctx.fill();
  });
  ctx.fillStyle = getComputedStyle(document.body).getPropertyValue('--muted');
  ctx.font = '12px Tajawal, sans-serif';
  ctx.fillText(`${values[0]} سم`, 12, 16);
  ctx.fillText(`${values[values.length - 1]} سم`, width - 58, height - 5);
}

function renderTimeline(observations, watering, fertilization) {
  const entries = [
    ...observations.map(item => ({ date: item.observed_at, type: 'مراقبة', note: item.symptoms || item.notes || item.health_status })),
    ...watering.map(item => ({ date: item.watered_at, type: 'سقي', note: `${item.water_liters} لتر · ${item.method || 'الطريقة غير محددة'}` })),
    ...fertilization.map(item => ({ date: item.applied_at, type: 'تسميد', note: `${item.fertilizer_type} · ${item.quantity} ${item.npk ? '· NPK ' + item.npk : ''}` }))
  ].sort((a, b) => String(b.date).localeCompare(String(a.date)));
  $('#activityTimeline').innerHTML = entries.slice(0, 40).map(item =>
    `<article class="timeline-item"><strong>${esc(item.type)}</strong><time>${esc(item.date)}</time><p>${esc(item.note || '—')}</p></article>`
  ).join('') || '<p class="muted">ستظهر هنا سجلات المراقبة والسقي والتسميد.</p>';
}

async function loadPlantMonitoring() {
  const plantId = $('#monitorPlantSelect').value;
  dashboardState.activePlant = plantId || '';
  if (!plantId) {
    $('#activityTimeline').innerHTML = '<p class="muted">اختر نباتاً لعرض سجلاته.</p>';
    $('#plantGallery').innerHTML = '';
    return;
  }
  try {
    const [observations, watering, fertilization, images] = await Promise.all([
      api(`/api/farm/plants/${plantId}/observations`),
      api(`/api/farm/plants/${plantId}/watering`),
      api(`/api/farm/plants/${plantId}/fertilization`),
      api(`/api/farm/plants/${plantId}/images`)
    ]);
    drawGrowthChart(observations.items);
    renderTimeline(observations.items, watering.items, fertilization.items);
    $('#plantGallery').innerHTML = images.items.map(image =>
      `<figure><img src="${esc(image.url)}" alt="${esc(image.caption || 'صورة النبات')}" loading="lazy"><figcaption>${esc(image.caption || image.uploaded_at)}</figcaption><button class="danger-btn" type="button" data-delete-image="${image.id}">حذف الصورة</button></figure>`
    ).join('') || '<p class="muted">لا توجد صور لهذا النبات بعد.</p>';
  } catch (error) { toast(error.message); }
}

async function loadNotifications() {
  const result = await api('/api/notifications');
  const now = new Date();
  $('#notificationsList').innerHTML = result.items.map(item => {
    const overdue = item.due_at && new Date(item.due_at) < now && !item.is_read;
    return `<article class="farm-card farm-list-card ${overdue ? 'notification-overdue' : ''}">
      <div><h3>${esc(item.title)}</h3><p>${esc(item.message || item.plant_name || 'تذكير زراعي')}</p><small>${esc(item.due_at || item.created_at)} · ${esc(item.kind)}</small></div>
      ${item.is_read ? '<span class="muted">تمت</span>' : `<button class="reset-btn" type="button" data-read-notice="${item.id}">تمت</button>`}
    </article>`;
  }).join('') || '<p class="muted">لا توجد تنبيهات مسجلة.</p>';
}

async function loadFieldGallery() {
  const fieldId = $('#fieldImageSelect').value;
  if (!fieldId) {
    $('#fieldGallery').innerHTML = '<p class="muted">أضف حقلاً لرفع صوره.</p>';
    return;
  }
  try {
    const result = await api(`/api/fields/${fieldId}/images`);
    $('#fieldGallery').innerHTML = result.items.map(image =>
      `<figure><img src="${esc(image.url)}" alt="${esc(image.caption || 'صورة الحقل')}" loading="lazy"><figcaption>${esc(image.caption || image.uploaded_at)}</figcaption><button class="danger-btn" type="button" data-delete-image="${image.id}">حذف الصورة</button></figure>`
    ).join('') || '<p class="muted">لا توجد صور لهذا الحقل بعد.</p>';
  } catch (error) { toast(error.message); }
}

async function initFarm() {
  try {
    await Promise.all([loadFarmData(), loadCropsIntoFarm()]);
  } catch (error) { reportError(error); }

  $('#fieldForm').addEventListener('submit', event => {
    event.preventDefault();
    const form = event.currentTarget;
    const id = form.elements.id.value;
    const method = id ? 'PUT' : 'POST';
    const url = id ? `/api/fields/${id}` : '/api/fields';
    void submitJsonForm(form, url, method, async () => {
      $('#fieldCancel').classList.add('hidden');
      $('#fieldSave').textContent = 'إضافة الحقل';
      await loadFarmData();
    });
  });
  $('#fieldCancel').addEventListener('click', () => {
    $('#fieldForm').reset();
    $('#fieldForm').elements.id.value = '';
    $('#fieldSave').textContent = 'إضافة الحقل';
    $('#fieldCancel').classList.add('hidden');
  });
  $('#fieldsList').addEventListener('click', handleFarmListClick);
  $('#plantsList').addEventListener('click', handleFarmListClick);
  $('#fieldImageSelect').addEventListener('change', () => void loadFieldGallery());
  $('#fieldGallery').addEventListener('click', handleImageDelete);
  $('#plantGallery').addEventListener('click', handleImageDelete);
  $('#fieldImageForm').addEventListener('submit', async event => {
    event.preventDefault();
    const fieldId = $('#fieldImageSelect').value;
    if (!fieldId) return toast('اختر حقلاً أولاً.');
    try {
      await api(`/api/fields/${fieldId}/images`, {
        method: 'POST', body: new FormData(event.currentTarget)
      });
      event.currentTarget.reset();
      await loadFieldGallery();
      reportSuccess('تم رفع صورة الحقل بنجاح.');
    } catch (error) { toast(error.message); }
  });
  $('#plantForm').addEventListener('submit', event => {
    event.preventDefault();
    void submitJsonForm(event.currentTarget, '/api/farm/plants', 'POST', loadFarmData);
  });
  $('#monitorPlantSelect').addEventListener('change', () => void loadPlantMonitoring());

  $('#observationForm').addEventListener('submit', event => {
    event.preventDefault();
    if (!dashboardState.activePlant) return toast('اختر نباتاً أولاً.');
    void submitJsonForm(event.currentTarget, `/api/farm/plants/${dashboardState.activePlant}/observations`, 'POST', async () => {
      await Promise.all([loadPlantMonitoring(), loadFarmData()]);
    });
  });
  $('#wateringForm').addEventListener('submit', event => {
    event.preventDefault();
    if (!dashboardState.activePlant) return toast('اختر نباتاً أولاً.');
    void submitJsonForm(event.currentTarget, `/api/farm/plants/${dashboardState.activePlant}/watering`, 'POST', async () => {
      await Promise.all([loadPlantMonitoring(), loadFarmData()]);
    });
  });
  $('#fertilizationForm').addEventListener('submit', event => {
    event.preventDefault();
    if (!dashboardState.activePlant) return toast('اختر نباتاً أولاً.');
    void submitJsonForm(event.currentTarget, `/api/farm/plants/${dashboardState.activePlant}/fertilization`, 'POST', async () => {
      await Promise.all([loadPlantMonitoring(), loadFarmData()]);
    });
  });
  $('#imageForm').addEventListener('submit', async event => {
    event.preventDefault();
    if (!dashboardState.activePlant) return toast('اختر نباتاً أولاً.');
    try {
      const response = await api(`/api/farm/plants/${dashboardState.activePlant}/images`, {
        method: 'POST', body: new FormData(event.currentTarget)
      });
      event.currentTarget.reset();
      await loadPlantMonitoring();
      reportSuccess('تم رفع الصورة الخاصة بنجاح.');
    } catch (error) { toast(error.message); }
  });
  $('#reminderForm').addEventListener('submit', event => {
    event.preventDefault();
    void submitJsonForm(event.currentTarget, '/api/notifications', 'POST', loadNotifications);
  });
  $('#notificationsList').addEventListener('click', async event => {
    const button = event.target.closest('[data-read-notice]');
    if (!button) return;
    try {
      await api(`/api/notifications/${button.dataset.readNotice}`, { method: 'PATCH' });
      await loadNotifications();
    } catch (error) { toast(error.message); }
  });
}

const cropFormFields = ['id', 'ar', 'fr', 'scientific', 'group', 'wiki', 'ph_min', 'ph_max', 'soil', 'planting', 'season', 'nutrition', 'irrigation', 'symptoms', 'varieties', 'harvest', 'source_ids'];
function setCropForm(crop) {
  const form = $('#adminCropForm');
  for (const key of cropFormFields) {
    const field = form.elements.namedItem(key);
    if (field) field.value = crop?.[key] ?? '';
  }
  $('#adminCropDelete').classList.toggle('hidden', !crop);
  $('#adminCropSave').textContent = crop ? 'حفظ التعديلات' : 'إضافة إلى الموسوعة';
  $('#adminCropForm').elements.id.readOnly = Boolean(crop);
  $('#adminCropMessage').textContent = '';
}

function setSourceForm(source) {
  const form = $('#adminSourceForm');
  for (const key of ['id', 'title', 'organization', 'url', 'note']) {
    form.elements.namedItem(key).value = source?.[key] ?? '';
  }
  form.elements.id.readOnly = Boolean(source);
  $('#adminSourceDelete').classList.toggle('hidden', !source);
  $('#adminSourceSave').textContent = source ? 'حفظ تعديلات المرجع' : 'إضافة المرجع';
  $('#adminSourceMessage').textContent = '';
}

function setNutrientForm(nutrient) {
  const form = $('#adminNutrientForm');
  for (const key of ['symbol', 'name', 'class', 'mobility', 'visual', 'verify', 'caution']) {
    form.elements.namedItem(key).value = nutrient?.[key] ?? '';
  }
  form.elements.symbol.readOnly = Boolean(nutrient);
  $('#adminNutrientDelete').classList.toggle('hidden', !nutrient);
  $('#adminNutrientSave').textContent = nutrient ? 'حفظ تعديلات العنصر' : 'إضافة العنصر';
  $('#adminNutrientMessage').textContent = '';
  const preview = $('#adminNutrientImagePreview');
  preview.classList.toggle('hidden', !nutrient?.image_path);
  if (nutrient?.image_path) preview.src = `/api/nutrient-images/${encodeURIComponent(nutrient.symbol)}?v=${Date.now()}`;
}

async function loadAdmin() {
  const [crops, users, sources, nutrients, summary] = await Promise.all([
    api('/api/crops?limit=500'), api('/api/admin/users'), api('/api/sources'),
    api('/api/nutrients'), api('/api/admin/summary')
  ]);
  $('#siteCropCount').textContent = crops.count;
  $('#siteUserCount').textContent = summary.users;
  $('#sitePlantCount').textContent = summary.plants;
  $('#siteSourceCount').textContent = sources.items.length;
  $('#adminUsers').innerHTML = users.items.map(user => `
    <tr><td>${esc(user.full_name)}</td><td>${esc(user.username)}</td><td>${esc(user.email)}</td><td>${esc(user.roles || '—')}</td>
    <td>${user.is_active ? 'نشط' : 'معطل'}</td><td><button class="reset-btn" type="button" data-user-status="${user.id}" data-active="${user.is_active ? '0' : '1'}">${user.is_active ? 'تعطيل' : 'تفعيل'}</button></td></tr>
  `).join('') || '<tr><td colspan="6">لا يوجد مستخدمون.</td></tr>';
  $('#adminCropSelect').innerHTML = '<option value="">إضافة سجل جديد</option>' +
    crops.items.map(crop => `<option value="${esc(crop.id)}">${esc(crop.ar)}</option>`).join('');
  $('#adminSourceSelect').innerHTML = '<option value="">إضافة مرجع جديد</option>' +
    sources.items.map(source => `<option value="${esc(source.id)}">${esc(source.organization)} — ${esc(source.title)}</option>`).join('');
  $('#adminCropImageSelect').innerHTML = '<option value="">اختر نباتاً</option>' +
    crops.items.map(crop => `<option value="${esc(crop.id)}">${esc(crop.ar)}</option>`).join('');
  $('#adminNutrientSelect').innerHTML = '<option value="">إضافة عنصر جديد</option>' +
    nutrients.items.map(nutrient => `<option value="${esc(nutrient.symbol)}">${esc(nutrient.symbol)} — ${esc(nutrient.name)}</option>`).join('');
  $('#adminNutrientImageSelect').innerHTML = '<option value="">اختر عنصراً</option>' +
    nutrients.items.map(nutrient => `<option value="${esc(nutrient.symbol)}">${esc(nutrient.symbol)} — ${esc(nutrient.name)}</option>`).join('');
  $('#adminCropSelect').onchange = async event => {
    if (!event.target.value) return setCropForm(null);
    try { setCropForm(await api(`/api/crops/${encodeURIComponent(event.target.value)}`)); }
    catch (error) { toast(error.message); }
  };
  $('#adminCropForm').onsubmit = async event => {
    event.preventDefault();
    const data = formObject(event.currentTarget);
    const editing = Boolean($('#adminCropSelect').value);
    for (const key of ['ph_min', 'ph_max']) data[key] = data[key] === '' ? null : Number(data[key]);
    const url = editing ? `/api/crops/${encodeURIComponent(data.id)}` : '/api/crops';
    try {
      await api(url, { method: editing ? 'PUT' : 'POST', body: JSON.stringify(data) });
      $('#adminCropMessage').textContent = 'تم الحفظ بنجاح.';
      event.currentTarget.reset();
      await loadAdmin();
      setCropForm(null);
      $('#adminCropSelect').value = '';
    } catch (error) { $('#adminCropMessage').textContent = error.message; }
  };
  $('#adminCropDelete').onclick = async () => {
    const id = $('#adminCropSelect').value;
    if (!id || !window.confirm('تأكيد حذف النبات من الموسوعة العامة؟ سيبقى سجل المزرعة الشخصية دون ارتباط بالموسوعة.')) return;
    try {
      await api(`/api/crops/${encodeURIComponent(id)}`, { method: 'DELETE' });
      await loadAdmin();
      setCropForm(null);
      $('#adminCropSelect').value = '';
    } catch (error) { toast(error.message); }
  };
  $('#adminUsers').onclick = async event => {
    const button = event.target.closest('[data-user-status]');
    if (!button) return;
    const active = button.dataset.active === '1';
    if (!window.confirm(`${active ? 'تفعيل' : 'تعطيل'} هذا الحساب؟`)) return;
    try {
      await api(`/api/admin/users/${button.dataset.userStatus}/status`, {
        method: 'PATCH', body: JSON.stringify({ is_active: active })
      });
      await loadAdmin();
    } catch (error) { toast(error.message); }
  };
  $('#adminSourceSelect').onchange = event => {
    const source = sources.items.find(item => item.id === event.target.value);
    setSourceForm(source || null);
  };
  $('#adminSourceForm').onsubmit = async event => {
    event.preventDefault();
    const data = formObject(event.currentTarget);
    const editing = Boolean($('#adminSourceSelect').value);
    try {
      await api(editing ? `/api/sources/${encodeURIComponent(data.id)}` : '/api/sources', {
        method: editing ? 'PUT' : 'POST',
        body: JSON.stringify(data)
      });
      event.currentTarget.reset();
      await loadAdmin();
      setSourceForm(null);
      $('#adminSourceSelect').value = '';
    } catch (error) { $('#adminSourceMessage').textContent = error.message; }
  };
  $('#adminSourceDelete').onclick = async () => {
    const id = $('#adminSourceSelect').value;
    if (!id || !window.confirm('تأكيد حذف هذا المرجع؟')) return;
    try {
      await api(`/api/sources/${encodeURIComponent(id)}`, { method: 'DELETE' });
      await loadAdmin();
      setSourceForm(null);
      $('#adminSourceSelect').value = '';
    } catch (error) { toast(error.message); }
  };
  $('#adminCropImageForm').onsubmit = async event => {
    event.preventDefault();
    const cropId = $('#adminCropImageSelect').value;
    if (!cropId) return toast('اختر نباتاً أولاً.');
    try {
      await api(`/api/crops/${encodeURIComponent(cropId)}/image`, {
        method: 'POST', body: new FormData(event.currentTarget)
      });
      event.currentTarget.reset();
      $('#adminCropImagePreview').src = `/api/crop-images/${encodeURIComponent(cropId)}?v=${Date.now()}`;
      $('#adminCropImagePreview').classList.remove('hidden');
      await loadAdmin();
      reportSuccess('تم تحديث صورة النبات العامة.');
    } catch (error) { toast(error.message); }
  };
  $('#adminCropImageSelect').onchange = async event => {
    const crop = crops.items.find(item => item.id === event.target.value);
    const preview = $('#adminCropImagePreview');
    preview.classList.toggle('hidden', !crop?.image_path);
    if (crop?.image_path) preview.src = `/api/crop-images/${encodeURIComponent(crop.id)}?v=${Date.now()}`;
  };
  $('#adminNutrientSelect').onchange = event => {
    setNutrientForm(nutrients.items.find(item => item.symbol === event.target.value) || null);
  };
  $('#adminNutrientForm').onsubmit = async event => {
    event.preventDefault();
    const data = formObject(event.currentTarget);
    const editing = Boolean($('#adminNutrientSelect').value);
    try {
      await api(editing ? `/api/nutrients/${encodeURIComponent(data.symbol)}` : '/api/nutrients', {
        method: editing ? 'PUT' : 'POST', body: JSON.stringify(data)
      });
      event.currentTarget.reset();
      await loadAdmin();
      setNutrientForm(null);
      $('#adminNutrientSelect').value = '';
    } catch (error) { $('#adminNutrientMessage').textContent = error.message; }
  };
  $('#adminNutrientDelete').onclick = async () => {
    const symbol = $('#adminNutrientSelect').value;
    if (!symbol || !window.confirm('تأكيد حذف العنصر من دليل التغذية؟')) return;
    try {
      await api(`/api/nutrients/${encodeURIComponent(symbol)}`, { method: 'DELETE' });
      await loadAdmin();
      setNutrientForm(null);
      $('#adminNutrientSelect').value = '';
    } catch (error) { toast(error.message); }
  };
  $('#adminNutrientImageSelect').onchange = event => {
    const nutrient = nutrients.items.find(item => item.symbol === event.target.value);
    const preview = $('#adminNutrientImagePreview');
    preview.classList.toggle('hidden', !nutrient?.image_path);
    if (nutrient?.image_path) preview.src = `/api/nutrient-images/${encodeURIComponent(nutrient.symbol)}?v=${Date.now()}`;
  };
  $('#adminNutrientImageForm').onsubmit = async event => {
    event.preventDefault();
    const symbol = $('#adminNutrientImageSelect').value;
    if (!symbol) return toast('اختر عنصراً أولاً.');
    try {
      await api(`/api/nutrients/${encodeURIComponent(symbol)}/image`, {
        method: 'POST', body: new FormData(event.currentTarget)
      });
      event.currentTarget.reset();
      $('#adminNutrientImagePreview').src = `/api/nutrient-images/${encodeURIComponent(symbol)}?v=${Date.now()}`;
      $('#adminNutrientImagePreview').classList.remove('hidden');
      await loadAdmin();
      reportSuccess('تم تحديث صورة أعراض النقص.');
    } catch (error) { toast(error.message); }
  };
}

function initDashboardNavigation() {
  const links = [...document.querySelectorAll('[data-dashboard-link]')];
  const pages = [...document.querySelectorAll('[data-dashboard-page]')];
  const subTargets = {
    watering: 'wateringForm',
    fertilization: 'fertilizationForm',
    images: 'imageForm'
  };

  const activate = (requestedPage = 'overview') => {
    const page = subTargets[requestedPage] ? 'monitoring' : requestedPage;
    pages.forEach(element => element.classList.toggle('dashboard-page-active', element.dataset.dashboardPage === page));
    links.forEach(link => link.classList.toggle('active', link.dataset.dashboardLink === requestedPage));

    const targetId = subTargets[requestedPage];
    if (targetId) {
      window.setTimeout(() => {
        const target = document.getElementById(targetId);
        target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        target?.querySelector('input, select, textarea, button')?.focus({ preventScroll: true });
      }, 80);
    }
  };

  links.forEach(link => {
    link.addEventListener('click', () => {
      const page = link.dataset.dashboardLink;
      if (location.hash !== `#${page}`) history.replaceState(null, '', `#${page}`);
      activate(page);
    });
  });
  window.addEventListener('hashchange', () => activate(location.hash.slice(1)));
  activate(location.hash.slice(1) || 'overview');
}

function initTheme() {
  try {
    if (localStorage.getItem('agri-dark') === '1') document.body.classList.add('dark');
    $('#themeToggle').textContent = document.body.classList.contains('dark') ? '☀' : '☾';
    $('#themeToggle').addEventListener('click', () => {
      document.body.classList.toggle('dark');
      const dark = document.body.classList.contains('dark');
      try { localStorage.setItem('agri-dark', dark ? '1' : '0'); } catch (_) { /* Optional preference. */ }
      $('#themeToggle').textContent = dark ? '☀' : '☾';
    });
  } catch (_) { /* The theme toggle remains usable if browser storage is disabled. */ }
}

async function initAccountSettings() {
  const form = $('#accountSettingsForm');
  try {
    const result = await api('/api/account');
    for (const key of ['full_name', 'username', 'email']) {
      form.elements.namedItem(key).value = result.user[key] || '';
    }
  } catch (error) {
    toast(error.message);
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const result = await api('/api/account', {
        method: 'PUT', body: JSON.stringify(formObject(form))
      });
      form.elements.namedItem('full_name').value = result.user.full_name;
      form.elements.namedItem('username').value = result.user.username;
      form.elements.namedItem('email').value = result.user.email;
      form.elements.namedItem('current_password').value = '';
      form.elements.namedItem('new_password').value = '';
      form.elements.namedItem('confirm_password').value = '';
      const displayName = document.querySelector('.account-links .account-link');
      if (displayName && displayName.tagName === 'SPAN') displayName.textContent = result.user.full_name;
      const greeting = document.querySelector('.dashboard-welcome h1');
      if (greeting) greeting.textContent = `مرحباً، ${result.user.full_name}`;
      reportSuccess('تم تحديث إعدادات الحساب.');
    } catch (error) { toast(error.message); }
  });
}

async function handleImageDelete(event) {
  const button = event.target.closest('[data-delete-image]');
  if (!button || !window.confirm('حذف هذه الصورة نهائياً؟')) return;
  try {
    await api(`/api/images/${button.dataset.deleteImage}`, { method: 'DELETE' });
    await Promise.all([loadPlantMonitoring(), loadFieldGallery()]);
  } catch (error) { toast(error.message); }
}

document.addEventListener('DOMContentLoaded', () => {
  initDashboardNavigation();
  initTheme();
  void initAccountSettings();
  if (window.AGRI_IS_ADMIN) void loadAdmin().catch(reportError);
  else void initFarm();
}, { once: true });
