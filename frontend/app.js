// Twiggy Genie frontend - plain JS, calls the real backend API.
const API = (window.__API_BASE__ || '').replace(/\/$/, '');
const state = { token: localStorage.getItem('twiggy_token') || '', user: null, history: [] };

const $ = (id) => document.getElementById(id);
function toast(msg) {
  const t = $('toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(window.__toastT); window.__toastT = setTimeout(() => t.classList.remove('show'), 3000);
}
async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (state.token) headers['Authorization'] = `Bearer ${state.token}`;
  const res = await fetch(API + path, { ...opts, headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
  let data = null;
  try { data = await res.json(); } catch (_) {}
  if (!res.ok) {
    const msg = (data && (data.detail || data.error)) || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data;
}

// ---------------- Auth ----------------
function showApp() {
  $('authView').classList.add('hidden');
  $('appView').classList.remove('hidden');
  $('logoutBtn').classList.remove('hidden');
  $('userLabel').textContent = state.user ? `${state.user.username || state.user.id} · ${state.user.diet}` : '';
  fillProfile();
  loadCart(); loadOrders();
}
function showAuth() {
  $('authView').classList.remove('hidden');
  $('appView').classList.add('hidden');
  $('logoutBtn').classList.add('hidden');
  $('userLabel').textContent = '';
}
function fillProfile() {
  if (!state.user) return;
  $('pfDiet').value = state.user.diet;
  $('pfCity').value = state.user.city;
  $('pfAllergens').value = (state.user.allergens || []).join(', ');
  $('pfBudget').value = state.user.budget ?? '';
  $('pfAddress').value = state.user.address ?? '';
}
async function doLogin() {
  $('loginErr').classList.add('hidden');
  try {
    const data = await api('/api/auth/login', { method: 'POST', body: { username: $('loginUser').value.trim(), password: $('loginPass').value } });
    state.token = data.token; localStorage.setItem('twiggy_token', data.token);
    state.user = data.profile; showApp();
  } catch (e) { $('loginErr').textContent = e.message; $('loginErr').classList.remove('hidden'); }
}
async function doSignup() {
  $('signupErr').classList.add('hidden');
  const allergens = $('suAllergens').value.split(',').map(s => s.trim()).filter(Boolean);
  const budgetRaw = $('suBudget').value.trim();
  try {
    const data = await api('/api/auth/signup', { method: 'POST', body: {
      username: $('suUser').value.trim(), password: $('suPass').value, diet: $('suDiet').value,
      allergens, city: $('suCity').value, budget: budgetRaw ? parseInt(budgetRaw) : null, address: $('suAddress').value.trim() || null,
    }});
    state.token = data.token; localStorage.setItem('twiggy_token', data.token);
    state.user = data.profile; showApp();
  } catch (e) { $('signupErr').textContent = e.message; $('signupErr').classList.remove('hidden'); }
}
async function doLogout() {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch (_) {}
  state.token = ''; localStorage.removeItem('twiggy_token'); state.user = null; state.history = []; showAuth();
}
async function saveProfile() {
  const allergens = $('pfAllergens').value.split(',').map(s => s.trim()).filter(Boolean);
  const budgetRaw = $('pfBudget').value.trim();
  try {
    const p = await api('/api/profile', { method: 'PUT', body: {
      diet: $('pfDiet').value, city: $('pfCity').value, allergens,
      budget: budgetRaw ? parseInt(budgetRaw) : null, address: $('pfAddress').value.trim(),
    }});
    state.user = p; $('userLabel').textContent = `${p.username || p.id} · ${p.diet}`;
    $('profileEditor').classList.add('hidden'); toast('Profile saved');
  } catch (e) { toast(e.message); }
}

// ---------------- Cart ----------------
async function loadCart() {
  try {
    const data = await api('/api/view_cart', { method: 'POST', body: {} });
    renderCart(data.cart);
  } catch (e) { $('cartItems').textContent = `Could not load cart: ${e.message}`; }
}
function renderCart(cart) {
  const box = $('cartItems');
  if (!cart || !cart.items || cart.items.length === 0) {
    box.innerHTML = '<div class="muted">Your cart is empty.</div>'; $('cartTotal').textContent = ''; return;
  }
  box.innerHTML = '';
  for (const it of cart.items) {
    const row = document.createElement('div'); row.className = 'cartItem';
    const left = document.createElement('div');
    left.innerHTML = `<div>${escapeHtml(it.name)}</div><div class="muted">₹${it.price} × ${it.quantity} = ₹${it.line_total}</div>`;
    const qty = document.createElement('div'); qty.className = 'qty';
    const minus = document.createElement('button'); minus.textContent = '−';
    const plus = document.createElement('button'); plus.textContent = '+';
    minus.onclick = () => changeQty(it.id, it.quantity - 1);
    plus.onclick = () => changeQty(it.id, it.quantity + 1);
    qty.append(minus, plus);
    row.append(left, qty); box.append(row);
  }
  $('cartTotal').textContent = `Total: ₹${cart.total}` + (cart.max_budget ? ` (budget ₹${cart.max_budget})` : '');
  $('previewBox').classList.add('hidden');
}
async function changeQty(dishId, qty) {
  try { const data = await api('/api/update_cart', { method: 'POST', body: { dish_id: dishId, quantity: qty } }); renderCart(data.cart); }
  catch (e) { toast(e.message); }
}
async function clearCart() { try { await api('/api/clear_cart', { method: 'POST', body: {} }); loadCart(); } catch (e) { toast(e.message); } }
async function previewOrder() {
  const box = $('previewBox'); box.classList.remove('hidden'); box.textContent = 'Preparing preview…';
  try {
    const p = await api('/api/preview_order', { method: 'POST', body: {} });
    box.innerHTML = `<div><strong>${escapeHtml(p.restaurant_name)}</strong></div>
      <div class="muted">Total ₹${p.total} · ETA ${p.eta_minutes} min</div>
      <div class="muted">Confirmation: ${escapeHtml(p.confirmation_id)}</div>
      <div style="margin-top:6px;">Confirm and place this order?</div>`;
    const yes = document.createElement('button'); yes.textContent = 'Yes, place order'; yes.style.marginTop = '6px';
    yes.onclick = () => placeOrder(p.confirmation_id, p.requires_high_value_confirmation);
    box.append(yes);
  } catch (e) { box.innerHTML = `<div class="msg error">${escapeHtml(e.message)}</div>`; }
}
async function placeOrder(confId, highValue) {
  try {
    let confirmHigh = false;
    if (highValue) { confirmHigh = confirm('Total is above ₹2000. Confirm again to place?'); if (!confirmHigh) return; }
    const o = await api('/api/place_order', { method: 'POST', body: { confirmation_id: confId, confirm_high_value: confirmHigh } });
    toast(`Order placed! #${o.order_id}`); $('previewBox').classList.add('hidden');
    loadCart(); loadOrders();
  } catch (e) { toast(e.message); }
}

// ---------------- Orders ----------------
async function loadOrders() {
  try {
    const data = await api('/api/orders', { method: 'GET' });
    const box = $('ordersList');
    if (!data.orders.length) { box.innerHTML = '<div class="muted">No orders yet.</div>'; return; }
    box.innerHTML = '';
    for (const o of data.orders) {
      const div = document.createElement('div'); div.className = 'cartItem'; div.style.flexDirection = 'column';
      div.innerHTML = `<div><strong>#${escapeHtml(o.id)}</strong> · ${escapeHtml(o.restaurant_name)} <span class="pill">${escapeHtml(o.status)}</span></div>
        <div class="muted">₹${o.total} · ETA ${o.eta_minutes} min</div>`;
      if (!['DELIVERED','CANCELLED','OUT_FOR_DELIVERY'].includes(o.status)) {
        const cancel = document.createElement('button'); cancel.textContent = 'Cancel'; cancel.className = 'secondary'; cancel.style.marginTop = '4px';
        cancel.onclick = async () => { try { await api('/api/cancel_order', { method: 'POST', body: { order_id: o.id } }); loadOrders(); toast('Order cancelled'); } catch (e) { toast(e.message); } };
        div.append(cancel);
      }
      box.append(div);
    }
  } catch (e) { $('ordersList').textContent = `Could not load orders: ${e.message}`; }
}

// ---------------- Chat ----------------
function escapeHtml(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function addMsg(cls, text) {
  const div = document.createElement('div'); div.className = `msg ${cls}`; div.textContent = text;
  $('chatLog').append(div); $('chatLog').scrollTop = $('chatLog').scrollHeight; return div;
}
async function sendChat() {
  const text = $('chatInput').value.trim();
  if (!text) return;
  $('chatInput').value = ''; $('sendBtn').disabled = true;
  addMsg('user', text);
  const assistantEl = addMsg('assistant', '…');
  let assistantText = '';
  const toolEvents = [];
  try {
    const res = await fetch(API + '/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${state.token}` },
      body: JSON.stringify({ message: text, history: state.history }),
    });
    if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(d.detail || `Chat failed (${res.status})`); }
    const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = '';
    while (true) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!chunk.startsWith('data: ')) continue;
        let ev; try { ev = JSON.parse(chunk.slice(6)); } catch (_) { continue; }
        if (ev.type === 'text') { assistantText += ev.content; assistantEl.textContent = assistantText; }
        else if (ev.type === 'tool_call') { addMsg('tool', `→ ${ev.name}(${JSON.stringify(ev.arguments)})`); toolEvents.push(ev); }
        else if (ev.type === 'tool_result') {
          const resStr = JSON.stringify(ev.result);
          addMsg('tool', `← ${ev.name}: ${resStr.length > 300 ? resStr.slice(0, 300) + '…' : resStr}`);
          if (['add_to_cart','preview_order','place_order','cancel_order'].includes(ev.name)) { loadCart(); loadOrders(); }
        }
        else if (ev.type === 'error') { addMsg('error', ev.message); }
      }
    }
    if (!assistantText) assistantEl.textContent = '(no text response)';
    state.history.push({ role: 'user', content: text }, { role: 'assistant', content: assistantText });
  } catch (e) {
    assistantEl.remove(); addMsg('error', e.message);
  } finally {
    $('sendBtn').disabled = false; $('chatInput').focus();
  }
}

// ---------------- Wiring ----------------
$('tabLogin').onclick = () => { $('tabLogin').classList.add('active'); $('tabLogin').classList.remove('secondary'); $('tabSignup').classList.remove('active'); $('tabSignup').classList.add('secondary'); $('loginForm').classList.remove('hidden'); $('signupForm').classList.add('hidden'); };
$('tabSignup').onclick = () => { $('tabSignup').classList.add('active'); $('tabSignup').classList.remove('secondary'); $('tabLogin').classList.remove('active'); $('tabLogin').classList.add('secondary'); $('signupForm').classList.remove('hidden'); $('loginForm').classList.add('hidden'); };
$('doLogin').onclick = doLogin;
$('doSignup').onclick = doSignup;
$('logoutBtn').onclick = doLogout;
$('saveProfile').onclick = saveProfile;
$('profileToggle').onclick = () => $('profileEditor').classList.toggle('hidden');
$('refreshCart').onclick = loadCart;
$('clearCartBtn').onclick = clearCart;
$('previewBtn').onclick = previewOrder;
$('sendBtn').onclick = sendChat;
$('chatInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') sendChat(); });

(async function boot() {
  if (!state.token) { showAuth(); return; }
  try {
    const user = await api('/api/profile', { method: 'GET' });
    state.user = user; showApp();
  } catch (_) { state.token = ''; localStorage.removeItem('twiggy_token'); showAuth(); }
})();
