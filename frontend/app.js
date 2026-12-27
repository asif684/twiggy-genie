// Twiggy Genie - frontend logic (plain JS, calls the real backend)
const API = (window.__API_BASE__ || '').replace(/\/$/, '');
const state = { token: '', user: null, history: [] };

function $(id) { return document.getElementById(id); }
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
}

let toastTimer = null;
function toast(msg) {
  const t = $('toast'); if (!t) return;
  t.textContent = msg; t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 3500);
}

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (state.token) headers['Authorization'] = 'Bearer ' + state.token;
  const res = await fetch(API + path, {
    ...opts, headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data && (data.detail || data.error)) || ('Request failed (' + res.status + ')'));
  return data;
}

// ---------- Auth views ----------
function showApp() {
  $('authView')?.classList.add('hidden');
  $('appView')?.classList.remove('hidden');
  $('logoutBtn')?.classList.remove('hidden');
  const ul = $('userLabel');
  if (ul && state.user) ul.textContent = (state.user.username || state.user.id) + ' · ' + state.user.diet;
  fillProfile();
  loadCart(); loadOrders();
}

function showAuth() {
  $('authView')?.classList.remove('hidden');
  $('appView')?.classList.add('hidden');
  $('logoutBtn')?.classList.add('hidden');
  const ul = $('userLabel'); if (ul) ul.textContent = '';
}

function fillProfile() {
  if (!state.user) return;
  const d = $('pfDiet'); if (d) d.value = state.user.diet;
  const c = $('pfCity'); if (c) c.value = state.user.city;
  const a = $('pfAllergens'); if (a) a.value = (state.user.allergens || []).join(', ');
  const b = $('pfBudget'); if (b) b.value = state.user.budget ?? '';
  const ad = $('pfAddress'); if (ad) ad.value = state.user.address ?? '';
}

async function doLogin() {
  const errEl = $('loginErr');
  errEl?.classList.add('hidden');
  try {
    const username = ($('loginUser')?.value || '').trim();
    const password = $('loginPass')?.value || '';
    if (!username || !password) throw new Error('Enter username and password.');
    const data = await api('/api/auth/login', { method: 'POST', body: { username, password } });
    state.token = data.token; state.user = data.profile;
    window.__TOKEN__ = state.token; // in-memory handle for automated tests; not persisted
    showApp(); toast('Welcome back!');
  } catch (e) {
    if (errEl) { errEl.textContent = e.message; errEl.classList.remove('hidden'); }
  }
}

async function doSignup() {
  const errEl = $('signupErr');
  errEl?.classList.add('hidden');
  try {
    const username = ($('suUser')?.value || '').trim();
    const password = $('suPass')?.value || '';
    if (!username || !password) throw new Error('Enter username and password.');
    const allergens = ($('suAllergens')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
    const budgetRaw = ($('suBudget')?.value || '').trim();
    const data = await api('/api/auth/signup', { method: 'POST', body: {
      username, password,
      diet: $('suDiet')?.value || 'veg',
      allergens, city: $('suCity')?.value || 'Bengaluru',
      budget: budgetRaw ? parseInt(budgetRaw, 10) : null,
      address: ($('suAddress')?.value || '').trim() || null,
    }});
    state.token = data.token; state.user = data.profile;
    window.__TOKEN__ = state.token; // in-memory handle for automated tests; not persisted
    showApp(); toast('Welcome to Twiggy Genie!');
  } catch (e) {
    if (errEl) { errEl.textContent = e.message; errEl.classList.remove('hidden'); }
  }
}

async function doLogout() {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch (_) {}
  state.token = ''; state.user = null; state.history = [];
  window.__TOKEN__ = '';
  showAuth(); toast('Logged out');
}

async function saveProfile() {
  try {
    const allergens = ($('pfAllergens')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
    const budgetRaw = ($('pfBudget')?.value || '').trim();
    const p = await api('/api/profile', { method: 'PUT', body: {
      diet: $('pfDiet')?.value, city: $('pfCity')?.value, allergens,
      budget: budgetRaw ? parseInt(budgetRaw, 10) : null,
      address: ($('pfAddress')?.value || '').trim(),
    }});
    state.user = p;
    const ul = $('userLabel'); if (ul) ul.textContent = (p.username || p.id) + ' · ' + p.diet;
    $('profileEditor')?.classList.add('hidden');
    toast('Profile saved');
  } catch (e) { toast(e.message); }
}

// ---------- Cart ----------
async function loadCart() {
  try {
    const data = await api('/api/view_cart', { method: 'POST', body: {} });
    renderCart(data.cart);
  } catch (e) {
    const box = $('cartItems'); if (box) box.textContent = 'Could not load cart: ' + e.message;
  }
}

function renderCart(cart) {
  const box = $('cartItems');
  const totalEl = $('cartTotal');
  if (!cart || !cart.items || !cart.items.length) {
    if (box) box.innerHTML = '<div class="muted">Cart is empty.</div>';
    if (totalEl) totalEl.textContent = '';
    $('previewBox')?.classList.add('hidden');
    return;
  }
  if (box) {
    box.innerHTML = '';
    for (const it of cart.items) {
      const row = document.createElement('div'); row.className = 'cart-item';
      row.innerHTML =
        '<div><div class="cart-item-name">' + escapeHtml(it.name) + '</div>' +
        '<div class="cart-item-meta">₹' + it.price + ' × ' + it.quantity + ' = ₹' + it.line_total + '</div></div>' +
        '<div class="cart-qty">' +
          '<button data-act="dec" data-id="' + it.id + '" data-qty="' + (it.quantity - 1) + '">−</button>' +
          '<span>' + it.quantity + '</span>' +
          '<button data-act="inc" data-id="' + it.id + '" data-qty="' + (it.quantity + 1) + '">+</button>' +
        '</div>';
      box.appendChild(row);
    }
    box.querySelectorAll('.cart-qty button').forEach(btn => {
      btn.addEventListener('click', () => changeQty(btn.dataset.id, parseInt(btn.dataset.qty, 10)));
    });
  }
  if (totalEl) totalEl.textContent = 'Total: ₹' + cart.total + (cart.max_budget ? ' (budget ₹' + cart.max_budget + ')' : '');
  $('previewBox')?.classList.add('hidden');
}

async function changeQty(dishId, qty) {
  try {
    const data = await api('/api/update_cart', { method: 'POST', body: { dish_id: dishId, quantity: qty } });
    renderCart(data.cart);
  } catch (e) { toast(e.message); }
}

async function clearCart() {
  try { await api('/api/clear_cart', { method: 'POST', body: {} }); loadCart(); }
  catch (e) { toast(e.message); }
}

// ---------- Preview / place ----------
async function previewOrder() {
  const box = $('previewBox'); const det = $('previewDetails');
  const show = (html) => { if (box) box.classList.remove('hidden'); if (det) det.innerHTML = html; };
  try {
    const p = await api('/api/preview_order', { method: 'POST', body: {} });
    // confirmation_id stays internal - never displayed
    show('<div class="preview-restaurant">' + escapeHtml(p.restaurant_name) + '</div>' +
         '<div class="preview-meta">Total ₹' + p.total + ' · ETA ' + p.eta_minutes + ' min</div>');
    const cp = $('confirmPlace');
    if (cp) cp.onclick = () => placeOrder(p.confirmation_id, p.requires_high_value_confirmation);
  } catch (e) {
    show('<div class="msg error">' + escapeHtml(e.message) + '</div>');
  }
}

let placing = false;
async function placeOrder(confirmationId, highValue) {
  if (placing) return; // prevent double "yes" creating two orders
  let confirmHigh = false;
  if (highValue) {
    if (!confirm('Total is above ₹2,000. Confirm again to place this order?')) return;
    confirmHigh = true;
  }
  placing = true;
  const cp = $('confirmPlace'); if (cp) cp.disabled = true;
  try {
    const o = await api('/api/place_order', { method: 'POST', body: { confirmation_id: confirmationId, confirm_high_value: confirmHigh } });
    toast('Order placed! #' + o.order_id);
    $('previewBox')?.classList.add('hidden');
    loadCart(); loadOrders();
  } catch (e) { toast(e.message); }
  finally { placing = false; if (cp) cp.disabled = false; }
}

// ---------- Orders ----------
async function loadOrders() {
  try {
    const data = await api('/api/orders', { method: 'GET' });
    const box = $('ordersList');
    if (!box) return;
    if (!data.orders.length) { box.innerHTML = '<div class="muted">No orders yet.</div>'; return; }
    box.innerHTML = '';
    for (const o of data.orders) {
      const div = document.createElement('div'); div.className = 'order';
      let actions = '';
      const cancellable = !['DELIVERED', 'CANCELLED', 'OUT_FOR_DELIVERY'].includes(o.status);
      div.innerHTML =
        '<div class="order-title">#' + escapeHtml(o.id) + ' · ' + escapeHtml(o.restaurant_name) + '<span class="pill ' + o.status + '">' + o.status + '</span></div>' +
        '<div class="order-meta">₹' + o.total + ' · ETA ' + o.eta_minutes + ' min</div>';
      if (cancellable) {
        const cancel = document.createElement('button');
        cancel.textContent = 'Cancel'; cancel.className = 'btn secondary'; cancel.style.marginTop = '8px';
        cancel.onclick = async () => {
          try { await api('/api/cancel_order', { method: 'POST', body: { order_id: o.id } }); loadOrders(); toast('Order cancelled'); }
          catch (e) { toast(e.message); }
        };
        div.appendChild(cancel);
      }
      box.appendChild(div);
    }
  } catch (e) {
    const box = $('ordersList'); if (box) box.textContent = 'Could not load orders: ' + e.message;
  }
}

// ---------- Chat (SSE streaming with tool trace) ----------
function addMsg(cls, text) {
  const div = document.createElement('div'); div.className = 'msg ' + cls; div.textContent = text;
  const log = $('chatLog');
  if (log) { log.appendChild(div); log.scrollTop = log.scrollHeight; }
  return div;
}

async function sendChat() {
  const input = $('chatInput'); const text = input ? input.value.trim() : '';
  if (!text || !state.token) return;
  input.value = '';
  const sendBtn = $('sendBtn'); if (sendBtn) sendBtn.disabled = true;
  addMsg('user', text);
  const assistantEl = addMsg('assistant', '…');
  let assistantText = '';
  try {
    const res = await fetch(API + '/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + state.token },
      body: JSON.stringify({ message: text, history: state.history }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.detail || ('Chat failed (' + res.status + ')'));
    }
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!chunk.startsWith('data: ')) continue;
        let ev; try { ev = JSON.parse(chunk.slice(6)); } catch (_) { continue; }
        if (ev.type === 'text') {
          assistantText += ev.content; assistantEl.textContent = assistantText;
          const log = $('chatLog'); if (log) log.scrollTop = log.scrollHeight;
        } else if (ev.type === 'tool_call') {
          addMsg('tool', '→ ' + ev.name + '(' + JSON.stringify(ev.arguments) + ')');
        } else if (ev.type === 'tool_result') {
          let s = ''; try { s = JSON.stringify(ev.result); } catch (_) {}
          addMsg('tool', '← ' + ev.name + ': ' + (s.length > 280 ? s.slice(0, 280) + '…' : s));
          if (['add_to_cart', 'preview_order', 'place_order', 'cancel_order'].includes(ev.name)) { loadCart(); loadOrders(); }
        } else if (ev.type === 'error') {
          addMsg('error', ev.message);
        }
      }
    }
    if (!assistantText) assistantEl.textContent = '(no response)';
    state.history.push({ role: 'user', content: text }, { role: 'assistant', content: assistantText });
  } catch (e) {
    assistantEl.remove(); addMsg('error', e.message);
  } finally {
    if (sendBtn) sendBtn.disabled = false;
    if (input) input.focus();
  }
}

// ---------- Wiring ----------
function bind(id, event, handler) {
  const el = $(id);
  if (el) el.addEventListener(event, handler);
}

bind('tabLogin', 'click', () => {
  $('tabLogin')?.classList.add('active'); $('tabSignup')?.classList.remove('active');
  $('loginForm')?.classList.remove('hidden'); $('signupForm')?.classList.add('hidden');
});
bind('tabSignup', 'click', () => {
  $('tabSignup')?.classList.add('active'); $('tabLogin')?.classList.remove('active');
  $('signupForm')?.classList.remove('hidden'); $('loginForm')?.classList.add('hidden');
});
bind('doLogin', 'click', doLogin);
bind('doSignup', 'click', doSignup);
bind('logoutBtn', 'click', doLogout);
bind('saveProfile', 'click', saveProfile);
bind('profileToggle', 'click', () => $('profileEditor')?.classList.toggle('hidden'));
bind('refreshCart', 'click', loadCart);
bind('clearCartBtn', 'click', clearCart);
bind('previewBtn', 'click', previewOrder);
bind('sendBtn', 'click', sendChat);
$('chatInput')?.addEventListener('keydown', (e) => { if (e.key === 'Enter') sendChat(); });

// Always start on the login page (never auto-login from storage)
showAuth();
