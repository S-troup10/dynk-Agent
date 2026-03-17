/* ═══════════════════════════════════════════════════════════════════════════
   DYNK Agent — Frontend Application Logic
   ═══════════════════════════════════════════════════════════════════════════ */

"use strict";

// ── State ─────────────────────────────────────────────────────────────────────
const state = {
  sessionId: null,
  pendingOptions: [],
  isLoading: false,
  apiKeyConfigured: false,
};

// ── DOM refs ──────────────────────────────────────────────────────────────────
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

// ── Utilities ─────────────────────────────────────────────────────────────────

function generateSessionId() {
  return 'sess_' + Math.random().toString(36).slice(2, 12);
}

function formatTime(date = new Date()) {
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function formatDate(iso) {
  const d = new Date(iso);
  return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

/** Very light Markdown → HTML (bold, italic, newlines, bullet lists) */
function renderMarkdown(text) {
  if (!text) return '';
  let html = escapeHtml(text);
  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  // Italic
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');
  // Code
  html = html.replace(/`(.+?)`/g, '<code>$1</code>');
  // Line breaks
  html = html.replace(/\n/g, '<br>');
  return html;
}

function renderStars(rating) {
  const full = Math.floor(rating);
  const half = rating % 1 >= 0.5 ? 1 : 0;
  const empty = 5 - full - half;
  return '★'.repeat(full) + (half ? '½' : '') + '☆'.repeat(empty);
}

// Toast notifications
let _toastContainer = null;
function getToastContainer() {
  if (!_toastContainer) {
    _toastContainer = document.createElement('div');
    _toastContainer.className = 'toast-container';
    document.body.appendChild(_toastContainer);
  }
  return _toastContainer;
}

function showToast(message, type = 'success', duration = 3500) {
  const container = getToastContainer();
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(20px)';
    toast.style.transition = 'all 0.3s ease';
    setTimeout(() => toast.remove(), 320);
  }, duration);
}

// ── API client ────────────────────────────────────────────────────────────────

async function apiPost(path, body) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return res.json();
}

async function apiGet(path) {
  const res = await fetch(path);
  return res.json();
}

async function apiDelete(path) {
  const res = await fetch(path, { method: 'DELETE' });
  return res.json();
}

// ── Setup Screen ──────────────────────────────────────────────────────────────

function showSetupScreen() {
  const overlay = document.getElementById('setupOverlay');
  if (overlay) overlay.classList.remove('hidden');
}

function hideSetupScreen() {
  const overlay = document.getElementById('setupOverlay');
  if (overlay) overlay.classList.add('hidden');
}

async function handleSetupSubmit(e) {
  e.preventDefault();
  const input = document.getElementById('apiKeyInput');
  const btn = document.getElementById('setupSubmitBtn');
  const key = input?.value?.trim();
  if (!key) return;

  btn.disabled = true;
  btn.innerHTML = '<span class="spin">↻</span> Connecting...';

  try {
    const result = await apiPost('/api/setup/api-key', { api_key: key });
    if (result.success) {
      state.apiKeyConfigured = true;
      hideSetupScreen();
      showToast('DYNK is connected and ready!', 'success');
      updateStatusDot(true);
    } else {
      showToast('Failed to save key. Please try again.', 'error');
    }
  } catch (err) {
    showToast('Connection error. Is the server running?', 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Connect DYNK';
  }
}

// ── Chat Interface ────────────────────────────────────────────────────────────

function getChatContainer() {
  return document.getElementById('chatContainer');
}

function getWelcomeScreen() {
  return document.getElementById('welcomeScreen');
}

function hideWelcomeScreen() {
  const ws = getWelcomeScreen();
  if (ws) ws.classList.add('hidden');
}

function showTypingIndicator() {
  const container = getChatContainer();
  if (!container) return;

  const row = document.createElement('div');
  row.className = 'typing-row';
  row.id = 'typingIndicator';
  row.innerHTML = `
    <div class="message-avatar agent">🛍️</div>
    <div class="typing-bubble">
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
    </div>`;
  container.appendChild(row);
  row.scrollIntoView({ behavior: 'smooth', block: 'end' });
}

function removeTypingIndicator() {
  const el = document.getElementById('typingIndicator');
  if (el) el.remove();
}

function appendUserMessage(text) {
  hideWelcomeScreen();
  const container = getChatContainer();
  if (!container) return;

  const row = document.createElement('div');
  row.className = 'message-row user';
  row.innerHTML = `
    <div class="message-avatar user">👤</div>
    <div class="message-content">
      <div class="message-bubble">${renderMarkdown(text)}</div>
      <div class="message-time">${formatTime()}</div>
    </div>`;
  container.appendChild(row);
  row.scrollIntoView({ behavior: 'smooth', block: 'end' });
}

function appendAgentMessage(text) {
  const container = getChatContainer();
  if (!container) return;

  const row = document.createElement('div');
  row.className = 'message-row agent';
  row.innerHTML = `
    <div class="message-avatar agent">🛍️</div>
    <div class="message-content">
      <div class="message-bubble">${renderMarkdown(text)}</div>
      <div class="message-time">${formatTime()}</div>
    </div>`;
  container.appendChild(row);
  row.scrollIntoView({ behavior: 'smooth', block: 'end' });
}

function appendProductOptions(options, query) {
  if (!options || options.length === 0) return;
  state.pendingOptions = options;

  const container = getChatContainer();
  if (!container) return;

  const section = document.createElement('div');
  section.className = 'options-section';

  const cardsHtml = options.map((opt, i) => {
    const isRecommended = i === 0; // First result = recommended
    const badge = opt.badge || (isRecommended ? 'Recommended' : `Option ${i + 1}`);

    const prosHtml = (opt.pros || [])
      .map(p => `<li>${escapeHtml(p)}</li>`)
      .join('');
    const consHtml = (opt.cons || [])
      .map(c => `<li>${escapeHtml(c)}</li>`)
      .join('');

    return `
      <div class="option-card ${isRecommended ? 'recommended' : ''}" data-index="${i}">
        <span class="option-badge">${escapeHtml(badge)}</span>
        <div class="option-image">${opt.image_placeholder || '📦'}</div>
        <div class="option-body">
          <div class="option-retailer">${escapeHtml(opt.retailer)}</div>
          <div class="option-name">${escapeHtml(opt.name)}</div>
          <div class="option-price">${opt.price_formatted || '$' + opt.price}</div>
          <div class="option-rating">
            <span class="stars">${renderStars(opt.rating || 0)}</span>
            <span>${opt.rating} (${(opt.reviews || 0).toLocaleString()} reviews)</span>
          </div>
          <div class="option-delivery">🚚 ${escapeHtml(opt.delivery || 'Standard shipping')}</div>
          <div class="option-pros-cons">
            <ul class="pros-list">${prosHtml}</ul>
            <ul class="cons-list">${consHtml}</ul>
          </div>
          <button class="option-select-btn" onclick="selectOption(${i})">
            ${isRecommended ? '✦ Select — Best Pick' : `Select Option ${i + 1}`}
          </button>
        </div>
      </div>`;
  }).join('');

  section.innerHTML = `
    <div class="options-header">✦ ${options.length} options found for "${escapeHtml(query || 'your search')}"</div>
    <div class="options-grid">${cardsHtml}</div>`;

  container.appendChild(section);
  section.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function selectOption(index) {
  const option = state.pendingOptions[index];
  if (!option) return;

  const confirmMsg = `I'll go with option ${index + 1} — ${option.name} from ${option.retailer} for ${option.price_formatted || '$' + option.price}`;
  appendUserMessage(confirmMsg);
  await sendToAgent(`yes, I'll take option ${index + 1}`);
}

function updateStatusDot(online) {
  const dot = document.getElementById('statusDot');
  const label = document.getElementById('statusLabel');
  if (dot) dot.className = `status-dot${online ? '' : ' offline'}`;
  if (label) label.textContent = online ? 'DYNK ready' : 'Not connected';
}

// ── Core send / receive ───────────────────────────────────────────────────────

async function sendToAgent(message) {
  if (state.isLoading) return;
  state.isLoading = true;

  const sendBtn = document.getElementById('sendBtn');
  if (sendBtn) sendBtn.disabled = true;

  showTypingIndicator();

  try {
    const response = await apiPost('/api/chat', {
      message,
      session_id: state.sessionId,
    });

    removeTypingIndicator();

    // Update session ID
    if (response.session_id) state.sessionId = response.session_id;

    // Handle API key setup needed
    if (response.needs_setup) {
      showSetupScreen();
      return;
    }

    const type = response.type || 'conversation';

    if (type === 'shopping' && response.options?.length > 0) {
      appendAgentMessage(response.message);
      appendProductOptions(response.options, response.query);
    } else if (type === 'order_confirmed') {
      appendAgentMessage(response.message);
      state.pendingOptions = [];
      showToast('Order placed successfully!', 'success');
    } else if (type === 'order_cancelled') {
      appendAgentMessage(response.message);
      state.pendingOptions = [];
    } else {
      appendAgentMessage(response.message || 'I encountered an issue. Please try again.');
    }
  } catch (err) {
    removeTypingIndicator();
    appendAgentMessage("I'm having trouble connecting. Please check the server is running.");
    showToast('Connection error', 'error');
  } finally {
    state.isLoading = false;
    if (sendBtn) sendBtn.disabled = false;
  }
}

async function handleSendMessage() {
  const input = document.getElementById('chatInput');
  if (!input) return;
  const text = input.value.trim();
  if (!text) return;

  input.value = '';
  input.style.height = 'auto';
  appendUserMessage(text);
  await sendToAgent(text);
}

function initChatInput() {
  const input = document.getElementById('chatInput');
  const sendBtn = document.getElementById('sendBtn');

  if (input) {
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        handleSendMessage();
      }
    });

    // Auto-resize textarea
    input.addEventListener('input', () => {
      input.style.height = 'auto';
      input.style.height = Math.min(input.scrollHeight, 160) + 'px';
    });
  }

  if (sendBtn) {
    sendBtn.addEventListener('click', handleSendMessage);
  }
}

function initSuggestionChips() {
  $$('.chip').forEach(chip => {
    chip.addEventListener('click', () => {
      const text = chip.textContent.trim();
      const input = document.getElementById('chatInput');
      if (input) {
        input.value = text;
        input.focus();
      }
    });
  });
}

// ── Setup form ────────────────────────────────────────────────────────────────
function initSetupForm() {
  const form = document.getElementById('setupForm');
  if (form) form.addEventListener('submit', handleSetupSubmit);
}

// ── New chat ──────────────────────────────────────────────────────────────────
function newChat() {
  state.sessionId = generateSessionId();
  state.pendingOptions = [];
  const container = getChatContainer();
  if (container) {
    // Remove all messages but keep the welcome screen
    $$('.message-row, .options-section, .typing-row', container).forEach(el => el.remove());
  }
  const ws = getWelcomeScreen();
  if (ws) ws.classList.remove('hidden');
  const input = document.getElementById('chatInput');
  if (input) input.focus();
}

// ── Status check ──────────────────────────────────────────────────────────────
async function checkStatus() {
  try {
    const status = await apiGet('/api/status');
    state.apiKeyConfigured = status.api_key_configured;
    updateStatusDot(true);
    if (!status.api_key_configured) {
      showSetupScreen();
    }
  } catch (err) {
    updateStatusDot(false);
    showToast('Cannot reach DYNK server', 'error', 5000);
  }
}

// ── History panel (loaded dynamically when visible) ───────────────────────────
async function loadHistory() {
  const container = document.getElementById('historyList');
  if (!container) return;

  try {
    const data = await apiGet('/api/history');
    const items = data.history || [];

    if (items.length === 0) {
      container.innerHTML = `
        <div class="history-empty">
          <div class="empty-icon">🛒</div>
          <p>No purchases yet.<br>Start shopping to see your history here.</p>
        </div>`;
      return;
    }

    container.innerHTML = items.map(item => `
      <div class="history-item">
        <div class="history-icon">🛍️</div>
        <div class="history-info">
          <div class="history-item-name">${escapeHtml(item.item)}</div>
          <div class="history-item-meta">${escapeHtml(item.retailer)} · ${formatDate(item.timestamp)}</div>
        </div>
        <div class="history-price">$${(item.price || 0).toFixed(2)}</div>
        <span class="status-pill ${item.status}">${item.status}</span>
      </div>`).join('');
  } catch (err) {
    container.innerHTML = '<p style="color:var(--text-muted);padding:20px;">Failed to load history.</p>';
  }
}

// ── Settings page logic ───────────────────────────────────────────────────────
async function loadSettings() {
  try {
    const settings = await apiGet('/api/settings');
    applySettingsToUI(settings);
  } catch (err) {
    showToast('Failed to load settings', 'error');
  }
}

function applySettingsToUI(settings) {
  const privacy = settings.privacy || {};
  const limits = settings.spending_limits || {};

  const setToggle = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.checked = Boolean(val);
  };
  const setInput = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.value = val;
  };

  setToggle('toggleShareName', privacy.share_real_name);
  setToggle('toggleShareAddress', privacy.share_address);
  setToggle('toggleRememberPurchases', privacy.remember_purchases);
  setToggle('toggleLearnPatterns', privacy.learn_patterns);
  setInput('limitPerTx', limits.per_transaction);
  setInput('limitDaily', limits.daily);
}

async function saveSettings() {
  const getToggle = id => document.getElementById(id)?.checked ?? false;
  const getNumber = id => parseFloat(document.getElementById(id)?.value || '0');

  const settings = {
    privacy: {
      share_real_name: getToggle('toggleShareName'),
      share_address: getToggle('toggleShareAddress'),
      remember_purchases: getToggle('toggleRememberPurchases'),
      learn_patterns: getToggle('toggleLearnPatterns'),
    },
    spending_limits: {
      per_transaction: getNumber('limitPerTx'),
      daily: getNumber('limitDaily'),
    },
  };

  try {
    const result = await apiPost('/api/settings', { settings });
    if (result.success) showToast('Settings saved', 'success');
    else showToast('Failed to save settings', 'error');
  } catch (err) {
    showToast('Error saving settings', 'error');
  }
}

// ── Payment management ────────────────────────────────────────────────────────
async function loadCards() {
  const container = document.getElementById('cardList');
  if (!container) return;

  try {
    const data = await apiGet('/api/payments');
    const cards = data.cards || [];

    if (cards.length === 0) {
      container.innerHTML = '<p style="color:var(--text-muted);padding:20px 22px;font-size:0.85rem;">No payment methods saved yet.</p>';
      return;
    }

    container.innerHTML = cards.map(card => `
      <div class="card-item" id="card-${card.id}">
        <div class="card-icon">💳</div>
        <div class="card-info">
          <div class="card-label">${escapeHtml(card.label)} ${card.is_default ? '<span class="default-badge">Default</span>' : ''}</div>
          <div class="card-number">${escapeHtml(card.type)} •••• ${escapeHtml(card.last4)}</div>
        </div>
        <div class="card-actions">
          ${!card.is_default ? `<button class="btn btn-ghost" style="padding:6px 12px;font-size:0.78rem;" onclick="setDefaultCard(${card.id})">Set Default</button>` : ''}
          <button class="btn btn-danger" style="padding:6px 12px;font-size:0.78rem;" onclick="deleteCard(${card.id})">Remove</button>
        </div>
      </div>`).join('');
  } catch (err) {
    container.innerHTML = '<p style="color:var(--text-muted);padding:20px;">Failed to load cards.</p>';
  }
}

async function setDefaultCard(id) {
  try {
    await apiPost(`/api/payments/${id}/default`, {});
    showToast('Default card updated', 'success');
    loadCards();
  } catch (err) {
    showToast('Failed to update default card', 'error');
  }
}

async function deleteCard(id) {
  if (!confirm('Remove this card?')) return;
  try {
    await apiDelete(`/api/payments/${id}`);
    showToast('Card removed', 'success');
    loadCards();
  } catch (err) {
    showToast('Failed to remove card', 'error');
  }
}

function showAddCardModal() {
  const existing = document.getElementById('addCardModal');
  if (existing) existing.remove();

  const modal = document.createElement('div');
  modal.className = 'modal-overlay';
  modal.id = 'addCardModal';
  modal.innerHTML = `
    <div class="modal-card">
      <div class="modal-title">Add Payment Card</div>
      <div class="modal-sub">Your card is encrypted and stored locally. It never leaves your machine.</div>
      <form id="addCardForm">
        <div class="form-group">
          <label class="form-label">Card Nickname</label>
          <input class="form-input" id="cardLabel" placeholder="e.g. Personal Visa" required>
        </div>
        <div class="form-group">
          <label class="form-label">Card Number</label>
          <input class="form-input" id="cardNumber" placeholder="4242 4242 4242 4242" maxlength="19" required>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
          <div class="form-group">
            <label class="form-label">Expiry</label>
            <input class="form-input" id="cardExpiry" placeholder="MM/YY" maxlength="5" required>
          </div>
          <div class="form-group">
            <label class="form-label">CVV</label>
            <input class="form-input" id="cardCvv" placeholder="123" maxlength="4" type="password" required>
          </div>
        </div>
        <div class="form-group">
          <label class="form-label">Card Type</label>
          <select class="form-input" id="cardType">
            <option value="Visa">Visa</option>
            <option value="Mastercard">Mastercard</option>
            <option value="Amex">American Express</option>
            <option value="Discover">Discover</option>
          </select>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" onclick="closeAddCardModal()">Cancel</button>
          <button type="submit" class="btn btn-primary" style="padding:11px;">Add Card</button>
        </div>
      </form>
    </div>`;

  document.body.appendChild(modal);

  // Format card number as user types
  document.getElementById('cardNumber')?.addEventListener('input', (e) => {
    let val = e.target.value.replace(/\D/g, '').slice(0, 16);
    e.target.value = val.replace(/(.{4})/g, '$1 ').trim();
  });

  document.getElementById('addCardForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('[type="submit"]');
    btn.disabled = true;
    btn.innerHTML = '<span class="spin">↻</span>';

    try {
      const result = await apiPost('/api/payments', {
        label: document.getElementById('cardLabel').value,
        number: document.getElementById('cardNumber').value,
        expiry: document.getElementById('cardExpiry').value,
        cvv: document.getElementById('cardCvv').value,
        card_type: document.getElementById('cardType').value,
        make_default: false,
      });

      if (result.success) {
        showToast('Card added securely', 'success');
        closeAddCardModal();
        loadCards();
      } else {
        showToast('Failed to add card', 'error');
        btn.disabled = false;
        btn.textContent = 'Add Card';
      }
    } catch (err) {
      showToast('Error saving card', 'error');
      btn.disabled = false;
      btn.textContent = 'Add Card';
    }
  });

  // Close on backdrop click
  modal.addEventListener('click', (e) => {
    if (e.target === modal) closeAddCardModal();
  });
}

function closeAddCardModal() {
  const modal = document.getElementById('addCardModal');
  if (modal) {
    modal.style.opacity = '0';
    setTimeout(() => modal.remove(), 200);
  }
}

// ── Site Accounts ─────────────────────────────────────────────────────────────

const SITE_META = {
  amazon:    { label: 'Amazon',    icon: '📦' },
  doordash:  { label: 'DoorDash',  icon: '🍔' },
  ubereats:  { label: 'Uber Eats', icon: '🛵' },
  instacart: { label: 'Instacart', icon: '🛒' },
};

async function loadAccounts() {
  const list = document.getElementById('accountList');
  if (!list) return;
  try {
    const data = await apiGet('/api/accounts');
    if (!data.accounts || data.accounts.length === 0) {
      list.innerHTML = '<p style="color:var(--text-muted);padding:20px 22px;font-size:0.85rem;">No accounts saved yet. Add your site logins so DYNK can place orders.</p>';
      return;
    }
    list.innerHTML = data.accounts.map(a => {
      const meta = SITE_META[a.site] || { label: a.site, icon: '🌐' };
      return `
        <div class="card-item" style="display:flex;align-items:center;justify-content:space-between;padding:14px 22px;">
          <div style="display:flex;align-items:center;gap:12px;">
            <span style="font-size:1.4rem;">${meta.icon}</span>
            <div>
              <div style="font-weight:600;color:var(--text-primary);">${meta.label}</div>
              <div style="font-size:0.8rem;color:var(--text-muted);">Credentials stored · encrypted</div>
            </div>
          </div>
          <button class="btn btn-ghost" style="padding:6px 12px;font-size:0.78rem;color:var(--danger,#f87171);"
            onclick="deleteAccount('${a.site}')">Remove</button>
        </div>`;
    }).join('');
  } catch (err) {
    list.innerHTML = '<p style="color:var(--text-muted);padding:20px 22px;font-size:0.85rem;">Error loading accounts.</p>';
  }
}

async function deleteAccount(site) {
  if (!confirm(`Remove your ${site} account?`)) return;
  try {
    await apiDelete(`/api/accounts/${site}`);
    showToast('Account removed', 'success');
    loadAccounts();
  } catch (err) {
    showToast('Failed to remove account', 'error');
  }
}

function showAddAccountModal() {
  const existing = document.getElementById('addAccountModal');
  if (existing) existing.remove();

  const modal = document.createElement('div');
  modal.className = 'modal-overlay';
  modal.id = 'addAccountModal';
  modal.innerHTML = `
    <div class="modal-card">
      <div class="modal-title">Add Site Account</div>
      <div class="modal-sub">Credentials are encrypted locally and never leave your machine.</div>
      <form id="addAccountForm">
        <div class="form-group">
          <label class="form-label">Site</label>
          <select class="form-input" id="accountSite">
            <option value="amazon">Amazon</option>
            <option value="doordash">DoorDash</option>
            <option value="ubereats">Uber Eats</option>
            <option value="instacart">Instacart</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Email</label>
          <input class="form-input" id="accountEmail" type="email" placeholder="you@example.com" required>
        </div>
        <div class="form-group">
          <label class="form-label">Password</label>
          <input class="form-input" id="accountPassword" type="password" placeholder="••••••••" required>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" onclick="closeAddAccountModal()">Cancel</button>
          <button type="submit" class="btn btn-primary" style="padding:11px;">Save Account</button>
        </div>
      </form>
    </div>`;

  document.body.appendChild(modal);

  document.getElementById('addAccountForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('[type="submit"]');
    btn.disabled = true;
    btn.innerHTML = '<span class="spin">↻</span>';
    try {
      const result = await apiPost('/api/accounts', {
        site: document.getElementById('accountSite').value,
        email: document.getElementById('accountEmail').value,
        password: document.getElementById('accountPassword').value,
      });
      if (result.success) {
        showToast('Account saved securely', 'success');
        closeAddAccountModal();
        loadAccounts();
      } else {
        showToast('Failed to save account', 'error');
        btn.disabled = false;
        btn.textContent = 'Save Account';
      }
    } catch (err) {
      showToast('Error saving account', 'error');
      btn.disabled = false;
      btn.textContent = 'Save Account';
    }
  });

  modal.addEventListener('click', (e) => {
    if (e.target === modal) closeAddAccountModal();
  });
}

function closeAddAccountModal() {
  const modal = document.getElementById('addAccountModal');
  if (modal) {
    modal.style.opacity = '0';
    setTimeout(() => modal.remove(), 200);
  }
}

// ── Page-specific init ────────────────────────────────────────────────────────

function initChatPage() {
  state.sessionId = generateSessionId();
  checkStatus();
  initChatInput();
  initSuggestionChips();
  initSetupForm();

  // New Chat button
  const newChatBtn = document.getElementById('newChatBtn');
  if (newChatBtn) newChatBtn.addEventListener('click', newChat);

  // Handle reorder prefill from history page
  const prefill = sessionStorage.getItem('dynk_prefill');
  if (prefill) {
    sessionStorage.removeItem('dynk_prefill');
    const input = document.getElementById('chatInput');
    if (input) {
      input.value = prefill;
      input.dispatchEvent(new Event('input'));
    }
  }

  // Load proactive suggestions after short delay
  setTimeout(loadProactiveSuggestions, 600);
}

function initSettingsPage() {
  loadSettings();
  loadCards();
  loadAccounts();

  const saveBtn = document.getElementById('saveSettingsBtn');
  if (saveBtn) saveBtn.addEventListener('click', saveSettings);

  const addCardBtn = document.getElementById('addCardBtn');
  if (addCardBtn) addCardBtn.addEventListener('click', showAddCardModal);

  const addAccountBtn = document.getElementById('addAccountBtn');
  if (addAccountBtn) addAccountBtn.addEventListener('click', showAddAccountModal);
}

function initHistoryPage() {
  loadHistoryPage();
}

// ── History Page ──────────────────────────────────────────────────────────────

const RETAILER_ICONS = {
  amazon: '📦', doordash: '🍔', 'uber eats': '🛵',
  instacart: '🛒', 'best buy': '🔷', walmart: '🛍️',
};

function retailerIcon(retailer = '') {
  const key = retailer.toLowerCase();
  for (const [k, v] of Object.entries(RETAILER_ICONS)) {
    if (key.includes(k)) return v;
  }
  return '🛒';
}

async function loadHistoryPage() {
  await Promise.all([loadHistoryStats(), loadHistoryOrders(), loadInsights()]);

  const clearBtn = document.getElementById('clearAllBtn');
  if (clearBtn) {
    clearBtn.addEventListener('click', async () => {
      if (!confirm('Delete all order history? This cannot be undone.')) return;
      try {
        await apiDelete('/api/history');
        showToast('History cleared', 'success');
        loadHistoryPage();
      } catch (e) {
        showToast('Failed to clear history', 'error');
      }
    });
  }
}

async function loadHistoryStats() {
  try {
    const s = await apiGet('/api/history/stats');
    const el = (id) => document.getElementById(id);
    if (el('statTotal'))   el('statTotal').textContent   = s.total_orders ?? '0';
    if (el('statSpent'))   el('statSpent').textContent   = s.total_spent != null ? `$${s.total_spent.toFixed(2)}` : '$0';
    if (el('statAvg'))     el('statAvg').textContent     = s.avg_order   != null ? `$${s.avg_order.toFixed(2)}`   : '$0';
    if (el('statRetailer'))el('statRetailer').textContent= s.top_retailer ? s.top_retailer.split(' ')[0] : '—';
  } catch (e) { /* silently fail */ }
}

async function loadInsights() {
  try {
    const data = await apiGet('/api/patterns');
    const panel = document.getElementById('insightsPanel');
    const list  = document.getElementById('insightsList');
    if (!panel || !list || !data.patterns?.length) return;

    const CONFIDENCE_MIN = 0.55;
    const summaries = data.patterns
      .filter(p => (p.confidence || 0) >= CONFIDENCE_MIN)
      .slice(0, 5)
      .map(p => {
        const pdata = typeof p.pattern_data === 'string'
          ? JSON.parse(p.pattern_data) : p.pattern_data;
        const pt = p.pattern_type;
        let icon = '✦', text = '';
        if (pt === 'time_of_day')         { icon = '🕐'; text = `Usually orders ${pdata.category} around ${pdata.time_label}`; }
        else if (pt === 'reorder_cycle')  { icon = '🔄'; text = `Reorders ${pdata.item} every ~${Math.round(pdata.avg_gap_days)} days`; }
        else if (pt === 'retailer_preference') { icon = '⭐'; text = `Prefers ${pdata.preferred_retailer} for ${pdata.category}`; }
        else if (pt === 'day_of_week')    { icon = '📅'; text = `Orders more on ${pdata.day}s`; }
        return text ? `<div class="insight-item"><span class="insight-icon">${icon}</span>${escapeHtml(text)}</div>` : '';
      }).filter(Boolean).join('');

    if (summaries) {
      list.innerHTML = summaries;
      panel.style.display = 'block';
    }
  } catch (e) { /* silently fail */ }
}

async function loadHistoryOrders() {
  const list = document.getElementById('orderList');
  const countEl = document.getElementById('historyCount');
  if (!list) return;

  try {
    const data = await apiGet('/api/history');
    const orders = data.history || [];

    if (countEl) countEl.textContent = `${orders.length} order${orders.length !== 1 ? 's' : ''}`;

    if (orders.length === 0) {
      list.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📋</div>
          <p>No orders yet. Ask DYNK to find something!</p>
        </div>`;
      return;
    }

    list.innerHTML = orders.map(o => {
      const meta = typeof o.metadata === 'object' ? o.metadata : {};
      const orderId = meta.order_id || '';
      const icon = retailerIcon(o.retailer);
      const date = formatDate(o.timestamp);
      const statusClass = `status-${(o.status || 'pending').toLowerCase()}`;
      const price = o.price ? `$${parseFloat(o.price).toFixed(2)}` : '—';

      return `
        <div class="order-card" id="order-${o.id}">
          <div class="order-icon">${icon}</div>
          <div class="order-info">
            <div class="order-name" title="${escapeHtml(o.item)}">${escapeHtml(o.item)}</div>
            <div class="order-meta">${escapeHtml(o.retailer)} · ${date}${orderId ? ' · ' + escapeHtml(orderId) : ''}</div>
          </div>
          <div class="order-price">${price}</div>
          <span class="order-status ${statusClass}">${o.status || 'pending'}</span>
          <button class="reorder-btn" onclick="reorderItem('${escapeHtml(o.item)}')">Reorder</button>
          <button class="order-delete-btn" title="Delete" onclick="deleteOrder(${o.id})">✕</button>
        </div>`;
    }).join('');

  } catch (e) {
    list.innerHTML = '<div class="empty-state"><p>Error loading history.</p></div>';
  }
}

async function deleteOrder(id) {
  const card = document.getElementById(`order-${id}`);
  if (card) {
    card.style.opacity = '0.4';
    card.style.pointerEvents = 'none';
  }
  try {
    await apiDelete(`/api/history/${id}`);
    showToast('Order removed', 'success');
    setTimeout(() => card?.remove(), 250);
    loadHistoryStats();
  } catch (e) {
    showToast('Failed to delete order', 'error');
    if (card) { card.style.opacity = ''; card.style.pointerEvents = ''; }
  }
}

function reorderItem(item) {
  // Navigate to chat with the reorder query pre-filled
  sessionStorage.setItem('dynk_prefill', `Find me ${item} again`);
  window.location.href = '/';
}

// ── Proactive Suggestion Banner (Chat Page) ────────────────────────────────────

async function loadProactiveSuggestions() {
  try {
    const data = await apiGet('/api/suggestions');
    const suggestions = data.suggestions || [];
    if (!suggestions.length) return;

    const chatArea = document.getElementById('chatMessages');
    if (!chatArea) return;

    // Only show if chat is empty (no messages yet)
    if (chatArea.children.length > 0) return;

    const banner = document.createElement('div');
    banner.id = 'suggestionBanner';
    banner.style.cssText = `
      background: linear-gradient(135deg, rgba(99,102,241,0.1), rgba(139,92,246,0.06));
      border: 1px solid rgba(99,102,241,0.2);
      border-radius: 14px; padding: 16px 20px; margin: 0 0 16px;
    `;
    banner.innerHTML = `
      <div style="font-size:0.75rem;font-weight:600;color:var(--accent);text-transform:uppercase;letter-spacing:0.07em;margin-bottom:10px;">
        ✦ Based on your habits
      </div>
      ${suggestions.map(s => `
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;cursor:pointer;"
             onclick="useSuggestion('${escapeHtml(s.query || s.message)}')">
          <span style="font-size:1rem;">${s.icon || '💡'}</span>
          <span style="font-size:0.875rem;color:var(--text-secondary);">${escapeHtml(s.message)}</span>
          <span style="margin-left:auto;font-size:0.75rem;color:var(--accent);font-weight:500;">Ask →</span>
        </div>
      `).join('')}
    `;
    chatArea.prepend(banner);
  } catch (e) { /* silently fail */ }
}

function useSuggestion(query) {
  if (!query) return;
  const input = document.getElementById('chatInput');
  if (input) {
    input.value = query;
    input.dispatchEvent(new Event('input'));
    input.focus();
  }
  document.getElementById('suggestionBanner')?.remove();
}

// ── Auto-init based on page ───────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  const page = document.body.dataset.page;
  if (page === 'chat') initChatPage();
  else if (page === 'settings') initSettingsPage();
  else if (page === 'history') initHistoryPage();
});
