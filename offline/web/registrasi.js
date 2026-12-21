/* CBT-SMAICH Offline LAN — Registrasi Controller */
document.addEventListener('DOMContentLoaded', () => {
    CBT.initTheme(['btn-reg-dark-mode']);
    CBT.initClock();

    const esc = CBT.esc;
    const regStatus = document.getElementById('reg-status');
    const roleInput = document.getElementById('reg-role');
    const boxSiswa = document.getElementById('select-siswa');
    const boxGuru = document.getElementById('select-guru');
    const btnSubmit = document.getElementById('btn-submit');
    const warningBox = document.getElementById('reg-warning');

    let statusRegSiswa = true;
    let statusRegGuru = true;
    let isAdminRegistrar = false;
    let masterMapel = [];
    let masterKelas = [];

    const setStatus = (t, m) => {
        regStatus.className = `auth-status ${t}`;
        regStatus.textContent = m;
    };

    const syncAll = (allId, selector) => {
        const all = document.getElementById(allId);
        const boxes = Array.from(document.querySelectorAll(selector));
        if (!all) return;
        const checked = boxes.filter(cb => cb.checked).length;
        all.checked = boxes.length > 0 && checked === boxes.length;
        all.indeterminate = checked > 0 && checked < boxes.length;
    };

    const buildGroup = (containerId, allId, cls, items, selected = [], onChangeExtra = null) => {
        const container = document.getElementById(containerId);
        if (!container) return;
        const sel = new Set(selected);
        const allHtml = isAdminRegistrar
            ? `<label style="padding-bottom:6px;margin-bottom:6px;border-bottom:1px solid var(--border-color);font-weight:800;color:var(--primary);"><input type="checkbox" id="${allId}"> <span>All</span></label>`
            : '';
        container.innerHTML = allHtml + (items.length
            ? items.map(it => `<label><input type="checkbox" class="${cls}" value="${esc(it)}" ${sel.has(it) ? 'checked' : ''}> ${esc(it)}</label>`).join('')
            : '<div style="font-size:0.82rem;color:var(--text-muted);">Belum ada data di Data Master.</div>');
        container.querySelectorAll(`.${cls}`).forEach(cb => cb.addEventListener('change', () => {
            syncAll(allId, `.${cls}`);
            if (onChangeExtra) onChangeExtra();
        }));
        document.getElementById(allId)?.addEventListener('change', (e) => {
            container.querySelectorAll(`.${cls}`).forEach(cb => { cb.checked = e.target.checked; });
            syncAll(allId, `.${cls}`);
            if (onChangeExtra) onChangeExtra();
        });
        syncAll(allId, `.${cls}`);
    };

    const getRoles = () => isAdminRegistrar
        ? Array.from(document.querySelectorAll('.reg-admin-role-cb:checked')).map(cb => cb.value)
        : [roleInput.value];

    const syncUI = () => {
        const roles = getRoles();
        const hasStudent = roles.includes('siswa');
        const hasTeacher = roles.includes('guru');
        const primary = roles.length === 1 ? roles[0] : (hasTeacher ? 'guru' : 'siswa');
        roleInput.value = primary;
        document.getElementById('lbl-role-massal').innerText = primary === 'guru' ? 'Guru' : 'Siswa';

        const regTitle = document.getElementById('reg-title');
        const uLabel = document.getElementById('username-label');
        const uInput = document.getElementById('reg-username');
        if (roles.length === 1 && roles[0] === 'siswa') {
            regTitle.innerText = 'REGISTRASI SISWA';
            uLabel.innerText = 'Nomor Peserta / NIS';
            uInput.placeholder = 'Masukkan NIS (10 Digit Angka)';
        } else if (roles.length === 1 && roles[0] === 'guru') {
            regTitle.innerText = 'REGISTRASI GURU';
            uLabel.innerText = 'ID Guru';
            uInput.placeholder = 'Contoh: E24H6-223';
        } else {
            regTitle.innerText = 'REGISTRASI MULTI-ROLE';
            uLabel.innerText = 'Username / NIS / ID Guru';
            uInput.placeholder = 'Masukkan Username / NIS / ID Guru';
        }

        boxSiswa.classList.toggle('active', roles.length === 1 && roles[0] === 'siswa');
        boxGuru.classList.toggle('active', roles.length === 1 && roles[0] === 'guru');

        document.getElementById('group-kelas-siswa').style.display = (!isAdminRegistrar && hasStudent && !hasTeacher) ? 'block' : 'none';
        document.getElementById('group-kelas-admin').style.display = (isAdminRegistrar && (hasStudent || hasTeacher)) ? 'block' : 'none';
        document.getElementById('group-mapel-guru').style.display = hasTeacher ? 'block' : 'none';
        document.getElementById('group-kelas-guru').style.display = (!isAdminRegistrar && hasTeacher) ? 'block' : 'none';

        const closed = !isAdminRegistrar && ((hasStudent && !statusRegSiswa) || (hasTeacher && !statusRegGuru));
        warningBox.style.display = closed ? 'block' : 'none';
        btnSubmit.disabled = closed;
        btnSubmit.innerHTML = closed ? '<i class="fas fa-lock"></i> PENDAFTARAN DITUTUP' : 'DAFTAR MANUAL';
        if (closed) {
            setStatus('error', 'Pendaftaran sedang ditutup oleh Administrator.');
        } else if (isAdminRegistrar) {
            setStatus('info', 'Mode Admin aktif. Anda dapat memilih multi-role dan menggunakan tombol All.');
        } else {
            setStatus('info', `Isi formulir pendaftaran ${hasTeacher ? 'guru' : 'siswa'} di bawah ini.`);
        }
    };

    const setRole = (role) => {
        roleInput.value = role;
        if (isAdminRegistrar) {
            document.querySelectorAll('.reg-admin-role-cb').forEach(cb => { cb.checked = cb.value === role; });
            syncAll('reg-role-all', '.reg-admin-role-cb');
        }
        syncUI();
    };
    boxSiswa.addEventListener('click', () => setRole('siswa'));
    boxGuru.addEventListener('click', () => setRole('guru'));

    async function init() {
        try {
            const [meRes, masterRes] = await Promise.all([
                CBT.api('/me').catch(() => ({ user: null })),
                CBT.api('/public/master'),
            ]);
            isAdminRegistrar = Boolean(meRes.user && CBT.isAdmin(meRes.user));
            statusRegSiswa = masterRes.status_registrasi?.siswa_aktif !== false;
            statusRegGuru = masterRes.status_registrasi?.guru_aktif !== false;
            masterMapel = masterRes.data_akademik?.list_mapel || [];
            masterKelas = masterRes.data_akademik?.list_kelas || [];

            const selKelas = document.getElementById('reg-kelas-siswa');
            selKelas.innerHTML = '<option value="" disabled selected>Pilih Kelas...</option>' +
                masterKelas.map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join('');

            if (isAdminRegistrar) {
                document.getElementById('admin-registration-options').style.display = 'block';
                buildGroup('reg-role-admin-container', 'reg-role-all', 'reg-admin-role-cb', ['siswa', 'guru', 'admin'], ['siswa'], syncUI);
                buildGroup('reg-kelas-admin-container', 'reg-kelas-admin-all', 'reg-kelas-admin-cb', masterKelas, []);
            }
            buildGroup('reg-mapel-container', 'reg-mapel-all', 'reg-mapel-cb', masterMapel, []);
            buildGroup('reg-kelas-guru-container', 'reg-kelas-guru-all', 'reg-kelas-cb', masterKelas, []);
            syncUI();
        } catch (err) {
            setStatus('error', 'Gagal memuat data server: ' + err.message);
        }
    }

    document.getElementById('btn-download-template')?.addEventListener('click', async () => {
        try {
            await CBT.download(`/templates/users/${roleInput.value}`);
        } catch (err) {
            setStatus('error', err.message);
        }
    });

    document.getElementById('upload-massal')?.addEventListener('change', async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        const role = roleInput.value;
        if (!confirm(`Impor dan daftarkan banyak akun ${role.toUpperCase()} sekaligus dari file Excel ini?`)) {
            e.target.value = '';
            return;
        }
        const statusLabel = document.getElementById('mass-upload-status');
        statusLabel.style.display = 'block';
        try {
            const buf = await file.arrayBuffer();
            const headers = { 'X-Role': role, 'X-Filename': file.name, 'Content-Type': 'application/octet-stream' };
            const tok = CBT.getToken();
            if (tok) headers['X-CBT-Session'] = tok;
            const res = await fetch('/api/register/massal', { method: 'POST', credentials: 'same-origin', headers, body: buf });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || 'Gagal mengimpor Excel.');
            setStatus('success', `Registrasi massal selesai. Berhasil: ${data.successCount} akun, gagal: ${data.errorCount}.`);
        } catch (err) {
            setStatus('error', 'Gagal memproses file Excel: ' + err.message);
        } finally {
            statusLabel.style.display = 'none';
            e.target.value = '';
        }
    });

    document.getElementById('register-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const roles = getRoles();
        const hasStudent = roles.includes('siswa');
        const hasTeacher = roles.includes('guru');
        if (!roles.length) return setStatus('error', 'Pilih minimal 1 role akun.');

        const nama = document.getElementById('reg-name').value.trim();
        const username = document.getElementById('reg-username').value.replace(/\s+/g, '').toUpperCase();
        const password = document.getElementById('reg-password').value;
        const confirmPw = document.getElementById('reg-confirm-password').value;

        if (password !== confirmPw) return setStatus('error', 'Password tidak cocok.');
        if (password.length < 6) return setStatus('error', 'Password minimal 6 karakter.');

        const mapel = hasTeacher ? Array.from(document.querySelectorAll('.reg-mapel-cb:checked')).map(cb => cb.value) : [];
        let kelas = [];
        if (isAdminRegistrar) {
            kelas = Array.from(document.querySelectorAll('.reg-kelas-admin-cb:checked')).map(cb => cb.value);
        } else if (hasTeacher) {
            kelas = Array.from(document.querySelectorAll('.reg-kelas-cb:checked')).map(cb => cb.value);
        } else if (hasStudent) {
            const k = document.getElementById('reg-kelas-siswa').value;
            if (!k) return setStatus('error', 'Pilih kelas siswa terlebih dahulu.');
            kelas = [k];
        }
        if (hasTeacher && !mapel.length) return setStatus('error', 'Pilih minimal 1 mata pelajaran.');
        if ((hasStudent || hasTeacher) && !kelas.length) return setStatus('error', 'Pilih minimal 1 kelas.');

        const orig = btnSubmit.innerHTML;
        btnSubmit.disabled = true;
        btnSubmit.innerHTML = '<i class="fas fa-spinner fa-spin"></i> MEMPROSES...';
        try {
            const res = await CBT.api('/register', {
                method: 'POST',
                body: { nama, username, password, role: roles, mapel, kelas }
            });
            if (res.admin_mode) {
                setStatus('success', `Akun berhasil dibuat (${roles.join(', ')}). Sesi Admin tetap aktif.`);
                document.getElementById('register-form').reset();
                syncUI();
            } else {
                setStatus('success', 'Akun berhasil dibuat! Mengalihkan ke halaman login...');
                setTimeout(() => { window.location.href = '/'; }, 900);
            }
        } catch (err) {
            setStatus('error', err.message);
        } finally {
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = orig;
        }
    });

    init();
});
