/* CBT-SMAICH Offline LAN — Shared Client Helpers */
window.CBT = (function () {
    const SESSION_KEY = 'cbt_offline_session';

    const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (m) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[m]));

    const getToken = () => sessionStorage.getItem(SESSION_KEY) || localStorage.getItem(SESSION_KEY) || '';
    const setToken = (tok) => {
        if (tok) {
            sessionStorage.setItem(SESSION_KEY, tok);
            localStorage.setItem(SESSION_KEY, tok);
        } else {
            sessionStorage.removeItem(SESSION_KEY);
            localStorage.removeItem(SESSION_KEY);
        }
    };

    async function api(path, opts = {}) {
        const headers = { ...(opts.headers || {}) };
        const tok = getToken();
        if (tok) headers['X-CBT-Session'] = tok;
        if (!(opts.body instanceof ArrayBuffer) && !(opts.body instanceof Uint8Array) && !(opts.body instanceof Blob) && typeof opts.body !== 'string' && opts.body !== undefined) {
            headers['Content-Type'] = 'application/json';
            opts = { ...opts, body: JSON.stringify(opts.body) };
        }
        const res = await fetch('/api' + path, { credentials: 'same-origin', ...opts, headers });
        const contentType = res.headers.get('Content-Type') || '';
        const data = contentType.includes('application/json') ? await res.json().catch(() => ({})) : await res.text();
        if (!res.ok) {
            const msg = (data && typeof data === 'object' && data.error) ? data.error : `Permintaan gagal (${res.status})`;
            const err = new Error(msg);
            err.status = res.status;
            throw err;
        }
        return data;
    }

    async function download(path, fallbackName) {
        const headers = {};
        const tok = getToken();
        if (tok) headers['X-CBT-Session'] = tok;
        const res = await fetch('/api' + path, { credentials: 'same-origin', headers });
        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.error || 'Gagal mengunduh file.');
        }
        const disp = res.headers.get('Content-Disposition') || '';
        const m = disp.match(/filename="([^"]+)"/);
        const filename = m ? m[1] : (fallbackName || 'download.xlsx');
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1500);
    }

    async function uploadMedia(file) {
        const headers = {
            'X-Filename': file.name,
            'Content-Type': file.type || 'application/octet-stream',
        };
        const tok = getToken();
        if (tok) headers['X-CBT-Session'] = tok;
        const buf = await file.arrayBuffer();
        const res = await fetch('/api/upload', { method: 'POST', credentials: 'same-origin', headers, body: buf });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'Gagal mengunggah file media.');
        return data;
    }

    function initTheme(buttonIds = []) {
        const saved = localStorage.getItem('theme');
        const hour = new Date().getHours();
        const isDark = saved ? saved === 'dark' : (hour >= 18 || hour < 6);
        document.body.classList.toggle('dark-mode', isDark);
        if (!saved) localStorage.setItem('theme', isDark ? 'dark' : 'light');

        const syncIcons = () => {
            const dark = document.body.classList.contains('dark-mode');
            buttonIds.forEach(id => {
                const btn = document.getElementById(id);
                const icon = btn?.querySelector('i');
                if (icon) {
                    icon.classList.toggle('fa-moon', !dark);
                    icon.classList.toggle('fa-sun', dark);
                }
            });
        };
        syncIcons();
        buttonIds.forEach(id => {
            const btn = document.getElementById(id);
            if (btn) {
                btn.addEventListener('click', () => {
                    document.body.classList.toggle('dark-mode');
                    localStorage.setItem('theme', document.body.classList.contains('dark-mode') ? 'dark' : 'light');
                    syncIcons();
                    window.dispatchEvent(new Event('cbt-theme-changed'));
                });
            }
        });
    }

    function initClock() {
        const els = document.querySelectorAll('#realtime-clock, .realtime-clock, .realtime-clock-display');
        if (!els.length) return;
        const tick = () => {
            const now = new Date();
            const dateStr = now.toLocaleDateString('id-ID', { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' });
            const timeStr = now.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).replace(/\./g, ':');
            const html = `<i class="far fa-calendar-alt"></i> ${dateStr} &nbsp;|&nbsp; <i class="far fa-clock"></i> ${timeStr} WIB`;
            els.forEach(el => { el.innerHTML = html; });
        };
        tick();
        setInterval(tick, 1000);
    }

    function customAlert(msg, type = 'info', title = '') {
        return new Promise((resolve) => {
            const modal = document.getElementById('modal-custom-alert');
            if (!modal) { alert(msg); return resolve(); }
            const icon = document.getElementById('alert-icon');
            const tEl = document.getElementById('alert-title');
            const mEl = document.getElementById('alert-message');
            if (icon) {
                const map = {
                    success: ['fa-check-circle', 'var(--success)'],
                    error: ['fa-times-circle', 'var(--danger)'],
                    warning: ['fa-exclamation-triangle', 'var(--warning)'],
                    info: ['fa-info-circle', 'var(--info)'],
                };
                const [cls, col] = map[type] || map.info;
                icon.className = `fas ${cls} fa-4x`;
                icon.style.color = col;
            }
            const defaultTitles = { success: 'Berhasil', error: 'Terjadi Kesalahan', warning: 'Peringatan', info: 'Informasi' };
            if (tEl) tEl.innerText = title || defaultTitles[type] || 'Informasi';
            if (mEl) mEl.innerText = msg;
            modal.style.display = 'flex';
            const btn = document.getElementById('btn-alert-ok');
            btn.onclick = () => { modal.style.display = 'none'; resolve(); };
        });
    }

    function customConfirm(msg, type = 'warning', title = 'Konfirmasi', okText = 'Ya, Lanjutkan') {
        return new Promise((resolve) => {
            const modal = document.getElementById('modal-custom-confirm');
            if (!modal) return resolve(confirm(msg));
            const icon = document.getElementById('confirm-icon');
            const tEl = document.getElementById('confirm-title');
            const mEl = document.getElementById('confirm-message');
            const btnOk = document.getElementById('btn-confirm-ok');
            const btnCancel = document.getElementById('btn-confirm-cancel');
            if (icon) icon.style.color = type === 'danger' ? 'var(--danger)' : 'var(--warning)';
            if (tEl) tEl.innerText = title;
            if (mEl) mEl.innerText = msg;
            if (btnOk) {
                btnOk.innerText = okText;
                btnOk.style.backgroundColor = type === 'danger' ? 'var(--danger)' : 'var(--primary)';
            }
            modal.style.display = 'flex';
            btnOk.onclick = () => { modal.style.display = 'none'; resolve(true); };
            btnCancel.onclick = () => { modal.style.display = 'none'; resolve(false); };
        });
    }

    function rolesOf(u) {
        if (!u) return [];
        return Array.isArray(u.role) ? u.role.map(r => String(r).toLowerCase()) : [String(u.role || '').toLowerCase()];
    }
    const isAdmin = (u) => rolesOf(u).includes('admin');
    const isGuru = (u) => {
        const rs = rolesOf(u);
        return rs.includes('guru') || rs.some(r => r !== 'siswa' && r !== 'admin');
    };
    const isStaff = (u) => isAdmin(u) || isGuru(u);

    async function logout() {
        try { await api('/logout', { method: 'POST', body: {} }); } catch (_) {}
        setToken('');
        localStorage.removeItem('userRole');
        window.location.replace('/');
    }

    function bindAkunSaya(getUser, onUpdated) {
        const modal = document.getElementById('modal-akun-saya');
        if (!modal) return;
        const btnOpen = document.getElementById('btn-open-akun-saya');
        const btnClose = document.getElementById('btn-close-akun-saya');
        const form = document.getElementById('form-akun-saya');
        const statusEl = document.getElementById('account-status');
        const setStatus = (t, m) => {
            if (!statusEl) return;
            statusEl.className = `auth-status ${t}`;
            statusEl.textContent = m;
        };
        const close = () => { modal.style.display = 'none'; };
        btnOpen?.addEventListener('click', () => {
            const u = getUser();
            if (!u) return;
            document.getElementById('account-name').value = u.nama || u.name || '';
            document.getElementById('account-username').value = u.username || '';
            document.getElementById('account-role').value = rolesOf(u).map(r => r.toUpperCase()).join(', ');
            const pwSec = document.getElementById('account-password-section');
            if (pwSec) pwSec.style.display = 'block';
            document.getElementById('account-current-password').value = '';
            document.getElementById('account-new-password').value = '';
            document.getElementById('account-confirm-password').value = '';
            setStatus('info', 'Perubahan nama/username dan password dapat disimpan dari sini.');
            modal.style.display = 'flex';
        });
        btnClose?.addEventListener('click', close);
        modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
        form?.addEventListener('submit', async (e) => {
            e.preventDefault();
            const nama = document.getElementById('account-name').value.trim();
            const username = document.getElementById('account-username').value.trim().toLowerCase();
            const current_password = document.getElementById('account-current-password').value;
            const new_password = document.getElementById('account-new-password').value;
            const confirm_password = document.getElementById('account-confirm-password').value;
            if (new_password && new_password !== confirm_password) {
                return setStatus('error', 'Konfirmasi password baru tidak cocok.');
            }
            const btn = document.getElementById('btn-save-akun-saya');
            const orig = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Menyimpan...';
            try {
                const res = await api('/me', { method: 'PUT', body: { nama, username, current_password, new_password } });
                setStatus('success', 'Profil akun berhasil diperbarui.');
                if (typeof onUpdated === 'function') onUpdated(res.user);
                setTimeout(close, 650);
            } catch (err) {
                setStatus('error', err.message);
            } finally {
                btn.disabled = false;
                btn.innerHTML = orig;
            }
        });
    }

    return { esc, getToken, setToken, api, download, uploadMedia, initTheme, initClock, customAlert, customConfirm, rolesOf, isAdmin, isGuru, isStaff, logout, bindAkunSaya };
})();

window.customAlert = window.CBT.customAlert;
window.customConfirm = window.CBT.customConfirm;
