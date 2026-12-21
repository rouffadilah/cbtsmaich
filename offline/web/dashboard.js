/* CBT-SMAICH Offline LAN — Full Dashboard Controller */
(function () {
    const esc = CBT.esc;
    let me = null;
    let adminFlag = false;
    let guruFlag = false;
    let userMapel = [];
    let listMapel = [];
    let listKelas = [];
    let allUsers = [];
    let allResults = [];
    let summaryPackages = [];
    let currentPkg = { mapel: '', kelasKey: '', questions: [] };
    let currentHasil = { mapel: '', kelas: '' };
    let editMasterMode = false;
    let lastChartData = {};
    let monitorTimer = null;
    let alertTimer = null;

    function applyGreeting() {
        const g = document.getElementById('greeting-text');
        if (g && me) g.innerText = `Assalamu'alaikum, ${me.nama || me.name} 🙏`;
    }

    function setSection(hash) {
        const clean = (hash || '#section-beranda').replace(/^#/, '');
        const isHasilDetail = clean === 'section-hasil-detail';
        const targetSection = isHasilDetail ? 'section-hasil' : (document.getElementById(clean) ? clean : 'section-beranda');

        if (targetSection === 'section-pengguna' && !adminFlag) {
            window.location.hash = 'section-beranda';
            return;
        }
        document.querySelectorAll('.content-section').forEach(s => s.classList.remove('active'));
        document.getElementById(targetSection)?.classList.add('active');
        document.querySelectorAll('.sub-nav-pill').forEach(b => {
            b.classList.toggle('active', b.dataset.nav === targetSection);
        });
        if (targetSection === 'section-hasil') {
            document.getElementById('hasil-summary-view').style.display = isHasilDetail ? 'none' : 'block';
            document.getElementById('hasil-detail-view').style.display = isHasilDetail ? 'block' : 'none';
        }
        if (targetSection === 'section-beranda') {
            loadMonitoring();
            if (!monitorTimer) monitorTimer = setInterval(loadMonitoring, 5000);
        } else if (monitorTimer) {
            clearInterval(monitorTimer);
            monitorTimer = null;
        }
        syncSecurityAlertVisibility();
        if (targetSection === 'section-beranda') renderChart(lastChartData);
    }

    // ------------------------------------------------------------------ CHART
    function renderChart(dataObj) {
        lastChartData = dataObj || {};
        const canvas = document.getElementById('chartPartisipasiMapel');
        if (!canvas) return;
        const rect = canvas.parentElement.getBoundingClientRect();
        const dpr = window.devicePixelRatio || 1;
        const w = Math.max(300, Math.floor(rect.width || 600));
        const h = Math.max(240, Math.floor(rect.height || 300));
        canvas.width = w * dpr;
        canvas.height = h * dpr;
        canvas.style.width = w + 'px';
        canvas.style.height = h + 'px';
        const ctx = canvas.getContext('2d');
        ctx.scale(dpr, dpr);

        const isDark = document.body.classList.contains('dark-mode');
        const textCol = isDark ? '#cbd5e1' : '#475569';
        const gridCol = isDark ? '#334155' : '#e2e8f0';
        ctx.clearRect(0, 0, w, h);

        const labels = Object.keys(lastChartData);
        const vals = Object.values(lastChartData);
        if (!labels.length) {
            ctx.fillStyle = textCol;
            ctx.font = '600 14px system-ui, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText('Belum ada data partisipasi ujian.', w / 2, h / 2);
            return;
        }
        const padL = 46, padR = 20, padT = 22, padB = 56;
        const chartW = w - padL - padR;
        const chartH = h - padT - padB;
        const maxVal = Math.max(1, ...vals);
        const steps = Math.min(5, maxVal);

        ctx.strokeStyle = gridCol;
        ctx.fillStyle = textCol;
        ctx.font = '600 11px system-ui, sans-serif';
        ctx.textAlign = 'right';
        for (let i = 0; i <= steps; i++) {
            const v = Math.round((maxVal * i) / steps);
            const y = padT + chartH - (v / maxVal) * chartH;
            ctx.beginPath();
            ctx.moveTo(padL, y);
            ctx.lineTo(w - padR, y);
            ctx.stroke();
            ctx.fillText(String(v), padL - 8, y + 4);
        }

        const slotW = chartW / labels.length;
        const barW = Math.min(54, Math.max(16, slotW * 0.56));
        labels.forEach((lbl, idx) => {
            const val = vals[idx];
            const barH = (val / maxVal) * chartH;
            const x = padL + idx * slotW + (slotW - barW) / 2;
            const y = padT + chartH - barH;
            ctx.fillStyle = 'rgba(16, 185, 129, 0.88)';
            ctx.beginPath();
            const r = Math.min(8, barW / 2, barH);
            ctx.moveTo(x + r, y);
            ctx.lineTo(x + barW - r, y);
            ctx.quadraticCurveTo(x + barW, y, x + barW, y + r);
            ctx.lineTo(x + barW, y + barH);
            ctx.lineTo(x, y + barH);
            ctx.lineTo(x, y + r);
            ctx.quadraticCurveTo(x, y, x + r, y);
            ctx.fill();

            ctx.fillStyle = textCol;
            ctx.font = '700 12px system-ui, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText(String(val), x + barW / 2, Math.max(14, y - 6));

            ctx.font = '600 11px system-ui, sans-serif';
            const short = lbl.length > 14 ? lbl.slice(0, 13) + '…' : lbl;
            ctx.fillText(short, x + barW / 2, padT + chartH + 20);
        });
    }

    // ------------------------------------------------------------------ MASTER
    async function loadMaster() {
        const res = await CBT.api('/master');
        listMapel = res.data_akademik?.list_mapel || [];
        listKelas = res.data_akademik?.list_kelas || [];
        const sw = document.getElementById('status-reg-all');
        if (sw) sw.checked = res.status_registrasi?.siswa_aktif !== false;
        renderMasterModal();
    }

    function renderMasterModal() {
        const cm = document.getElementById('list-master-mapel');
        const ck = document.getElementById('list-master-kelas');
        document.getElementById('count-mapel').innerText = listMapel.length;
        document.getElementById('count-kelas').innerText = listKelas.length;
        const rowHtml = (type, items) => items.length
            ? items.map(it => `<div style="display:flex;justify-content:space-between;align-items:center;padding:10px 12px;background:#f8fafc;border:1px solid var(--border-color);border-radius:8px;"><span>${esc(it)}</span>${editMasterMode ? `<button type="button" class="btn-icon text-danger" data-del-type="${type}" data-del-val="${esc(it)}"><i class="fas fa-trash-alt"></i></button>` : ''}</div>`).join('')
            : '<div style="text-align:center;color:var(--text-muted);padding:12px;">Kosong</div>';
        cm.innerHTML = rowHtml('mapel', listMapel);
        ck.innerHTML = rowHtml('kelas', listKelas);
        [cm, ck].forEach(box => box.querySelectorAll('[data-del-val]').forEach(btn => {
            btn.onclick = async () => {
                const t = btn.dataset.delType, v = btn.dataset.delVal;
                if (!(await CBT.customConfirm(`Hapus ${t === 'mapel' ? 'Mapel' : 'Kelas'} "${v}"?`, 'danger'))) return;
                await CBT.api(`/master?type=${encodeURIComponent(t)}&value=${encodeURIComponent(v)}`, { method: 'DELETE' });
                await loadMaster();
            };
        }));
    }

    // ------------------------------------------------------------------ USERS
    async function loadUsers() {
        if (!adminFlag) return;
        allUsers = await CBT.api('/users');
        document.getElementById('stat-siswa').innerText = allUsers.length;
        renderUsersTable();
    }

    function renderUsersTable() {
        const tbG = document.querySelector('#table-guru tbody');
        const tbM = document.querySelector('#table-gmail tbody');
        const tbS = document.querySelector('#table-siswa tbody');
        if (!tbG || !tbM || !tbS) return;

        const fgId = (document.getElementById('search-guru-id')?.value || '').toLowerCase();
        const fgNm = (document.getElementById('search-guru-nama')?.value || '').toLowerCase();
        const fgRl = (document.getElementById('search-guru-role')?.value || '').toLowerCase();
        const fgDt = (document.getElementById('search-guru-detail')?.value || '').toLowerCase();
        const fmEm = (document.getElementById('search-gmail-email')?.value || '').toLowerCase();
        const fmNm = (document.getElementById('search-gmail-nama')?.value || '').toLowerCase();
        const fmRl = (document.getElementById('search-gmail-role')?.value || '').toLowerCase();
        const fsNs = (document.getElementById('search-siswa-nis')?.value || '').toLowerCase();
        const fsNm = (document.getElementById('search-siswa-nama')?.value || '').toLowerCase();
        const fsRl = (document.getElementById('search-siswa-role')?.value || '').toLowerCase();
        const fsKl = (document.getElementById('search-siswa-kelas')?.value || '').toLowerCase();

        let hG = '', hM = '', hS = '';
        allUsers.forEach(u => {
            const roles = CBT.rolesOf(u);
            const roleDisp = roles.join(', ');
            const kelasStr = (u.kelas || []).join(', ') || '-';
            const mapelStr = (u.mapel || []).join(', ') || '-';
            const acts = `<div style="display:flex;gap:6px;justify-content:center;">
                <button type="button" class="btn-3d" style="background:var(--info);padding:6px 10px;font-size:0.82rem;" data-edit-u="${u.id}" title="Edit Akun"><i class="fas fa-edit"></i></button>
                <button type="button" class="btn-exit-modern" style="padding:6px 10px;font-size:0.82rem;" data-del-u="${u.id}" title="Hapus Akun"><i class="fas fa-trash"></i></button>
            </div>`;
            const isEmail = String(u.username || '').includes('@');
            if (isEmail) {
                if (u.username.toLowerCase().includes(fmEm) && u.nama.toLowerCase().includes(fmNm) && roleDisp.toLowerCase().includes(fmRl)) {
                    hM += `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.nama)}</td><td><span class="badge badge-info">${esc(roleDisp)}</span></td><td><small>Mapel: ${esc(mapelStr)}<br>Kelas: ${esc(kelasStr)}</small></td><td style="text-align:center;">${acts}</td></tr>`;
                }
            } else if (roles.some(r => r !== 'siswa')) {
                if (u.username.toLowerCase().includes(fgId) && u.nama.toLowerCase().includes(fgNm) && roleDisp.toLowerCase().includes(fgRl) && `${mapelStr} ${kelasStr}`.toLowerCase().includes(fgDt)) {
                    hG += `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.nama)}</td><td><span class="badge badge-warning">${esc(roleDisp)}</span></td><td><small>Mapel: ${esc(mapelStr)}<br>Kelas: ${esc(kelasStr)}</small></td><td style="text-align:center;">${acts}</td></tr>`;
                }
            } else {
                if (u.username.toLowerCase().includes(fsNs) && u.nama.toLowerCase().includes(fsNm) && roleDisp.toLowerCase().includes(fsRl) && kelasStr.toLowerCase().includes(fsKl)) {
                    hS += `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.nama)}</td><td><span class="badge badge-success">${esc(roleDisp)}</span></td><td>${esc(kelasStr)}</td><td style="text-align:center;">${acts}</td></tr>`;
                }
            }
        });
        tbG.innerHTML = hG || '<tr><td colspan="5" style="text-align:center;color:var(--text-muted);">Tidak ada data staf yang cocok.</td></tr>';
        tbM.innerHTML = hM || '<tr><td colspan="5" style="text-align:center;color:var(--text-muted);">Tidak ada data akun email yang cocok.</td></tr>';
        tbS.innerHTML = hS || '<tr><td colspan="5" style="text-align:center;color:var(--text-muted);">Tidak ada data siswa yang cocok.</td></tr>';

        document.querySelectorAll('[data-edit-u]').forEach(b => b.onclick = () => openEditUserModal(Number(b.dataset.editU)));
        document.querySelectorAll('[data-del-u]').forEach(b => b.onclick = async () => {
            const uid = Number(b.dataset.delU);
            if (!(await CBT.customConfirm('Hapus akun pengguna ini secara permanen?', 'danger', 'Hapus Pengguna', 'Ya, Hapus!'))) return;
            try {
                await CBT.api('/users/' + uid, { method: 'DELETE' });
                await loadUsers();
                await CBT.customAlert('Akun berhasil dihapus.', 'success');
            } catch (e) { await CBT.customAlert(e.message, 'error'); }
        });
    }

    function buildCheckGroup(containerId, cls, allId, items, selected = [], onChange = null) {
        const el = document.getElementById(containerId);
        if (!el) return;
        const sel = new Set(selected);
        el.innerHTML = `<label style="border-bottom:1px solid var(--border-color);padding-bottom:6px;margin-bottom:6px;font-weight:800;color:var(--primary);"><input type="checkbox" id="${allId}"> All</label>` +
            items.map(it => `<label><input type="checkbox" class="${cls}" value="${esc(it)}" ${sel.has(it) ? 'checked' : ''}> ${esc(it)}</label>`).join('');
        const sync = () => {
            const boxes = Array.from(el.querySelectorAll(`.${cls}`));
            const all = document.getElementById(allId);
            if (all) all.checked = boxes.length > 0 && boxes.every(b => b.checked);
            if (onChange) onChange();
        };
        el.querySelectorAll(`.${cls}`).forEach(cb => cb.onchange = sync);
        document.getElementById(allId).onchange = (e) => {
            el.querySelectorAll(`.${cls}`).forEach(cb => cb.checked = e.target.checked);
            sync();
        };
        sync();
    }

    function openEditUserModal(uid) {
        const u = allUsers.find(x => x.id === uid);
        if (!u) return;
        document.getElementById('edit-uid').value = u.id;
        document.getElementById('edit-nama').value = u.nama;
        document.getElementById('edit-username').value = u.username;
        document.getElementById('edit-login-password').value = '';
        document.getElementById('edit-login-password-confirm').value = '';

        const roles = CBT.rolesOf(u);
        const allRoles = Array.from(new Set(['siswa', 'guru', 'admin', ...roles]));
        const toggleRoleFields = () => {
            const selRoles = Array.from(document.querySelectorAll('.edit-role-cb:checked')).map(c => c.value);
            const hasGuru = selRoles.includes('guru') || selRoles.some(r => r !== 'siswa' && r !== 'admin');
            const hasSiswa = selRoles.includes('siswa');
            document.getElementById('group-edit-guru').style.display = hasGuru ? 'flex' : 'none';
            document.getElementById('group-edit-kelas-siswa').style.display = (!hasGuru && hasSiswa) ? 'block' : 'none';
        };
        buildCheckGroup('edit-role-container', 'edit-role-cb', 'edit-role-all', allRoles, roles, toggleRoleFields);
        buildCheckGroup('edit-kelas-siswa-container', 'edit-ks-cb', 'edit-ks-all', listKelas, u.kelas || []);
        buildCheckGroup('edit-mapel-container', 'edit-mp-cb', 'edit-mp-all', listMapel, u.mapel || []);
        buildCheckGroup('edit-kelas-guru-container', 'edit-kg-cb', 'edit-kg-all', listKelas, u.kelas || []);
        toggleRoleFields();
        document.getElementById('modal-edit-akun').style.display = 'flex';
    }

    // ------------------------------------------------------------------ QUESTIONS
    async function loadSummary() {
        const res = await CBT.api('/questions/summary');
        summaryPackages = res.summary || [];
        document.getElementById('stat-soal').innerText = res.total_questions || 0;
        const tbody = document.querySelector('#table-bank-soal-summary tbody');
        if (!tbody) return;
        if (!summaryPackages.length) {
            tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:26px;">Belum ada paket soal. Klik <b>Input Soal</b> untuk membuat atau mengimpor soal.</td></tr>';
            return;
        }
        tbody.innerHTML = summaryPackages.map((d, idx) => `
            <tr>
                <td><b style="color:var(--secondary);font-size:1rem;">${esc(d.mapel)}</b></td>
                <td><span style="font-weight:600;font-size:0.86rem;">${esc(d.classes.join(', '))}</span></td>
                <td><input type="datetime-local" id="jadwal-${idx}" class="ghost-input" value="${esc(d.jadwal)}" style="min-width:155px;"></td>
                <td style="text-align:center;"><input type="number" id="durasi-${idx}" class="ghost-input" value="${esc(d.durasi)}" placeholder="90" min="1" style="width:76px;text-align:center;"></td>
                <td style="text-align:center;">
                    <div style="display:flex;flex-direction:column;gap:5px;align-items:center;">
                        <div style="display:flex;gap:4px;align-items:center;">
                            <input type="text" id="token-${idx}" class="ghost-input" value="${esc(d.token)}" placeholder="KODE" style="text-transform:uppercase;font-weight:bold;color:var(--danger);width:86px;text-align:center;border:1px solid var(--border-color);padding:4px;">
                            <button type="button" class="btn-icon" style="color:white;background:var(--danger);padding:4px 7px;font-size:0.78rem;" title="Nonaktifkan Token" data-clear-token="${idx}"><i class="fas fa-power-off"></i></button>
                        </div>
                        <label style="font-size:0.75rem;font-weight:700;color:var(--info);display:flex;align-items:center;gap:4px;cursor:pointer;">
                            <input type="checkbox" id="acak-${idx}" ${d.acak ? 'checked' : ''}> Acak Soal
                        </label>
                    </div>
                </td>
                <td style="text-align:center;font-weight:700;">${d.count} Soal</td>
                <td style="text-align:center;">
                    <div style="display:flex;gap:4px;justify-content:center;">
                        <button type="button" class="btn-icon" style="color:var(--success);" title="Simpan Pengaturan" data-save-row="${idx}"><i class="fas fa-save"></i></button>
                        <button type="button" class="btn-icon" style="color:#0f766e;" title="Download Paket Excel" data-dl-pkg="${idx}"><i class="fas fa-file-excel"></i></button>
                        <button type="button" class="btn-icon" title="Kelola Soal" data-open-pkg="${idx}"><i class="fas fa-cog"></i></button>
                        <button type="button" class="btn-icon text-danger" title="Hapus Paket" data-del-pkg="${idx}"><i class="fas fa-trash-alt"></i></button>
                    </div>
                </td>
            </tr>`).join('');

        tbody.querySelectorAll('[data-save-row]').forEach(btn => btn.onclick = () => saveRowSettings(Number(btn.dataset.saveRow)));
        tbody.querySelectorAll('[data-clear-token]').forEach(btn => btn.onclick = () => {
            const i = Number(btn.dataset.clearToken);
            document.getElementById(`token-${i}`).value = '';
            saveRowSettings(i, true);
        });
        tbody.querySelectorAll('[data-dl-pkg]').forEach(btn => btn.onclick = async () => {
            const d = summaryPackages[Number(btn.dataset.dlPkg)];
            try {
                await CBT.download(`/export/questions?mapel=${encodeURIComponent(d.mapel)}&kelas_key=${encodeURIComponent(d.kelasKey)}`);
            } catch (e) { await CBT.customAlert(e.message, 'error'); }
        });
        tbody.querySelectorAll('[data-open-pkg]').forEach(btn => btn.onclick = () => {
            const d = summaryPackages[Number(btn.dataset.openPkg)];
            openPackageDetail(d.mapel, d.kelasKey);
        });
        tbody.querySelectorAll('[data-del-pkg]').forEach(btn => btn.onclick = async () => {
            const d = summaryPackages[Number(btn.dataset.delPkg)];
            if (!(await CBT.customConfirm(`Hapus SELURUH ${d.count} soal untuk paket "${d.mapel}" (${d.kelasKey})?`, 'danger', 'Hapus Paket'))) return;
            await CBT.api('/questions/package/delete', { method: 'POST', body: { mapel: d.mapel, kelasKey: d.kelasKey } });
            await loadSummary();
            await CBT.customAlert('Paket soal berhasil dihapus.', 'success');
        });
    }

    async function saveRowSettings(idx, clearedToken = false) {
        const d = summaryPackages[idx];
        const body = {
            mapel: d.mapel,
            classes: d.classes,
            jadwal: document.getElementById(`jadwal-${idx}`).value,
            durasi: document.getElementById(`durasi-${idx}`).value,
            token: document.getElementById(`token-${idx}`).value.toUpperCase().trim(),
            acak: document.getElementById(`acak-${idx}`).checked,
        };
        try {
            await CBT.api('/packages/settings', { method: 'PUT', body });
            await CBT.customAlert(clearedToken ? 'Token dinonaktifkan! Siswa dapat langsung masuk ujian.' : 'Pengaturan Jadwal, Durasi, Token, dan Acak Soal tersimpan!', 'success');
            await loadSummary();
        } catch (e) { await CBT.customAlert(e.message, 'error'); }
    }

    function renderMediaHtml(m, maxH = 180) {
        if (!m) return '';
        const url = typeof m === 'object' ? m.url : m;
        const type = typeof m === 'object' ? (m.type || 'image') : 'image';
        if (!url) return '';
        if (type === 'video') return `<video src="${esc(url)}" controls style="max-height:${maxH}px;max-width:100%;border-radius:8px;margin-top:8px;"></video>`;
        if (type === 'audio') return `<audio src="${esc(url)}" controls style="width:100%;max-width:340px;margin-top:8px;"></audio>`;
        return `<img src="${esc(url)}" style="max-height:${maxH}px;max-width:100%;object-fit:contain;border-radius:8px;border:1px solid var(--border-color);margin-top:8px;">`;
    }

    async function openPackageDetail(mapel, kelasKey) {
        currentPkg = { mapel, kelasKey, questions: [] };
        document.getElementById('view-summary-bank-soal').style.display = 'none';
        document.getElementById('view-soal-list').style.display = 'block';
        document.getElementById('label-mapel-edit').innerText = `Kelola Paket: ${mapel} (${kelasKey})`;
        const list = document.getElementById('list-soal');
        list.innerHTML = '<div style="text-align:center;padding:24px;">Memuat soal...</div>';
        const qs = await CBT.api(`/questions?mapel=${encodeURIComponent(mapel)}&kelas_key=${encodeURIComponent(kelasKey)}`);
        currentPkg.questions = qs;
        if (!qs.length) {
            list.innerHTML = '<div style="text-align:center;padding:24px;color:var(--text-muted);">Belum ada soal di paket ini.</div>';
            return;
        }
        list.innerHTML = qs.map((s, idx) => {
            let bodyHtml = `<div style="font-size:0.98rem;line-height:1.55;margin-bottom:8px;">${esc(s.teks_soal).replace(/\n/g, '<br>')}</div>${renderMediaHtml(s.media_soal, 190)}`;
            if (s.tipe === 'PG' || s.tipe === 'PGK') {
                bodyHtml += `<div style="display:flex;flex-direction:column;gap:6px;margin-top:10px;">` +
                    ['A', 'B', 'C', 'D', 'E'].map(k => {
                        const txt = s.opsi?.[k] || '';
                        const om = s.opsi_media?.[k];
                        if (!txt && !om) return '';
                        const isOk = s.tipe === 'PG' ? String(s.kunci_jawaban).toUpperCase() === k : (Array.isArray(s.kunci_jawaban) && s.kunci_jawaban.includes(k));
                        return `<div style="padding:7px 12px;border-radius:7px;border:1px solid ${isOk ? '#10b981' : 'var(--border-color)'};background:${isOk ? 'rgba(16,185,129,0.12)' : 'transparent'};font-size:0.9rem;">
                            <b>${k}.</b> ${esc(txt)} ${isOk ? '<span class="badge badge-success" style="margin-left:6px;">Kunci</span>' : ''}${renderMediaHtml(om, 110)}
                        </div>`;
                    }).join('') + `</div>`;
            } else if (s.tipe === 'Menjodohkan') {
                bodyHtml += `<div style="margin-top:10px;display:flex;flex-direction:column;gap:6px;">` +
                    (s.pasangan || []).map(p => `<div style="display:flex;gap:8px;align-items:center;"><span class="badge badge-info">${esc(p.kiri)}</span> <i class="fas fa-arrow-right"></i> <span class="badge badge-success">${esc(p.kanan)}</span></div>`).join('') + `</div>`;
            } else if (s.tipe === 'Essay' && s.kunci_jawaban) {
                bodyHtml += `<div style="margin-top:10px;padding:10px 12px;border-radius:8px;background:rgba(16,185,129,0.1);font-size:0.88rem;"><b>Referensi Jawaban:</b> ${esc(s.kunci_jawaban)}</div>`;
            }
            return `
            <div style="border:1px solid var(--border-color);border-radius:12px;padding:18px;background:var(--card-bg);">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
                    <div>
                        <span style="font-weight:800;color:var(--primary);font-size:1.05rem;">Soal ${s.nomor_soal}</span>
                        <span class="badge badge-info" style="margin-left:8px;">${esc(s.tipe)}</span>
                        <span class="badge badge-warning" style="margin-left:6px;">Bobot: ${s.bobot}</span>
                    </div>
                    <div style="display:flex;gap:4px;">
                        <button type="button" class="btn-icon" title="Geser Naik" data-move="${idx}" data-dir="-1" ${idx === 0 ? 'disabled' : ''}><i class="fas fa-arrow-up"></i></button>
                        <button type="button" class="btn-icon" title="Geser Turun" data-move="${idx}" data-dir="1" ${idx === qs.length - 1 ? 'disabled' : ''}><i class="fas fa-arrow-down"></i></button>
                        <button type="button" class="btn-icon" title="Preview Soal" data-prev="${s.id}"><i class="fas fa-eye"></i></button>
                        <button type="button" class="btn-icon" title="Edit Soal" data-edit="${s.id}"><i class="fas fa-edit"></i></button>
                        <button type="button" class="btn-icon text-danger" title="Hapus Soal" data-del="${s.id}"><i class="fas fa-trash-alt"></i></button>
                    </div>
                </div>
                ${bodyHtml}
            </div>
            <div style="text-align:center;margin:4px 0;"><button type="button" class="btn-3d" style="background:var(--card-bg);color:var(--success);border:1px solid var(--success);padding:4px 14px;font-size:0.78rem;box-shadow:none;" data-insert="${s.nomor_soal + 1}"><i class="fas fa-plus"></i> Sisipkan Soal di Sini</button></div>`;
        }).join('');

        list.querySelectorAll('[data-move]').forEach(b => b.onclick = async () => {
            const i = Number(b.dataset.move), dir = Number(b.dataset.dir);
            const target = i + dir;
            if (target < 0 || target >= qs.length) return;
            await CBT.api('/questions/reorder', { method: 'POST', body: { id_a: qs[i].id, id_b: qs[target].id } });
            await openPackageDetail(mapel, kelasKey);
        });
        list.querySelectorAll('[data-prev]').forEach(b => b.onclick = () => previewQuestion(Number(b.dataset.prev)));
        list.querySelectorAll('[data-edit]').forEach(b => b.onclick = () => openQuestionModal(qs.find(x => x.id === Number(b.dataset.edit))));
        list.querySelectorAll('[data-insert]').forEach(b => b.onclick = () => openQuestionModal(null, mapel, kelasKey, Number(b.dataset.insert)));
        list.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
            if (!(await CBT.customConfirm('Hapus soal ini?', 'danger', 'Hapus Soal'))) return;
            await CBT.api('/questions/' + b.dataset.del, { method: 'DELETE' });
            await openPackageDetail(mapel, kelasKey);
            await loadSummary();
        });
    }

    function previewQuestion(qid) {
        const s = currentPkg.questions.find(x => x.id === qid);
        if (!s) return;
        document.getElementById('preview-title').innerText = `Pratinjau Soal No. ${s.nomor_soal} (${s.tipe})`;
        let html = `<div style="font-size:1.1rem;line-height:1.6;margin-bottom:14px;">${esc(s.teks_soal).replace(/\n/g, '<br>')}</div>${renderMediaHtml(s.media_soal, 320)}`;
        if (s.tipe === 'PG' || s.tipe === 'PGK') {
            html += `<div style="display:flex;flex-direction:column;gap:8px;margin-top:12px;">` +
                ['A', 'B', 'C', 'D', 'E'].filter(k => s.opsi?.[k] || s.opsi_media?.[k]).map(k =>
                    `<label class="option-label"><input type="${s.tipe === 'PG' ? 'radio' : 'checkbox'}" name="pv"> <span><b>${k}.</b> ${esc(s.opsi?.[k] || '')}${renderMediaHtml(s.opsi_media?.[k], 140)}</span></label>`
                ).join('') + `</div>`;
        } else if (s.tipe === 'Menjodohkan') {
            html += `<div style="display:grid;gap:10px;margin-top:12px;">` +
                (s.pasangan || []).map(p => `<div style="display:flex;gap:12px;align-items:center;"><span class="badge badge-info">${esc(p.kiri)}</span> <i class="fas fa-arrow-right"></i> <select class="input-text" style="max-width:260px;"><option>-- Pilih Pasangan --</option>${(s.pasangan || []).map(x => `<option>${esc(x.kanan)}</option>`).join('')}</select></div>`).join('') + `</div>`;
        } else {
            html += `<textarea class="input-text" rows="5" placeholder="Area jawaban uraian siswa..."></textarea>`;
        }
        document.getElementById('preview-content').innerHTML = html;
        document.getElementById('modal-preview-soal').style.display = 'flex';
    }

    function buildOptionInputs() {
        const box = document.getElementById('pg-options');
        if (!box) return;
        box.innerHTML = `<label style="font-weight:700;display:block;margin-bottom:8px;">Opsi Jawaban A–E</label>` +
            ['A', 'B', 'C', 'D', 'E'].map(k => `
            <div style="border:1px solid var(--border-color);border-radius:10px;padding:10px 12px;margin-bottom:8px;">
                <div style="display:flex;gap:8px;align-items:center;margin-bottom:6px;">
                    <span class="badge badge-success" style="width:28px;justify-content:center;">${k}</span>
                    <input type="text" id="soal-opsi-${k}" class="input-text" placeholder="Opsi ${k}..." style="padding:7px 10px;font-size:0.9rem;">
                    <label class="kunci-pg-container" style="display:flex;align-items:center;gap:4px;font-size:0.78rem;font-weight:700;white-space:nowrap;"><input type="radio" name="kunci-pg" value="${k}"> Kunci</label>
                    <label class="kunci-pgk-container" style="display:none;align-items:center;gap:4px;font-size:0.78rem;font-weight:700;white-space:nowrap;"><input type="checkbox" class="kunci-pgk" value="${k}"> Benar</label>
                </div>
                <div style="display:flex;gap:8px;align-items:center;padding-left:36px;">
                    <select id="tipe-media-opsi-${k}" class="input-text" style="width:74px;padding:4px 6px;font-size:0.75rem;">
                        <option value="file">File</option><option value="url">URL</option>
                    </select>
                    <input type="file" id="media-opsi-${k}" accept="image/*,video/*,audio/*" style="flex:1;font-size:0.75rem;">
                    <input type="text" id="media-url-opsi-${k}" class="input-text" placeholder="http://... atau /uploads/..." style="flex:1;font-size:0.75rem;display:none;padding:5px 8px;">
                </div>
            </div>`).join('');
        ['A', 'B', 'C', 'D', 'E'].forEach(k => {
            document.getElementById(`tipe-media-opsi-${k}`).onchange = (e) => {
                document.getElementById(`media-opsi-${k}`).style.display = e.target.value === 'file' ? 'block' : 'none';
                document.getElementById(`media-url-opsi-${k}`).style.display = e.target.value === 'url' ? 'block' : 'none';
            };
        });
    }

    function addPasanganRow(kiri = '', kanan = '') {
        const cont = document.getElementById('pasangan-container');
        const div = document.createElement('div');
        div.className = 'pasangan-item';
        div.style.cssText = 'display:flex;gap:8px;align-items:center;';
        div.innerHTML = `<input type="text" class="input-text m-kiri" placeholder="Pernyataan kiri" value="${esc(kiri)}">
            <i class="fas fa-arrow-right"></i>
            <input type="text" class="input-text m-kanan" placeholder="Pasangan kanan" value="${esc(kanan)}">
            <button type="button" class="btn-icon text-danger"><i class="fas fa-times"></i></button>`;
        div.querySelector('button').onclick = () => div.remove();
        cont.appendChild(div);
    }

    function syncSoalTypeUI() {
        const t = document.getElementById('soal-tipe').value;
        document.getElementById('pg-options').style.display = (t === 'PG' || t === 'PGK') ? 'block' : 'none';
        document.getElementById('menjodohkan-options').style.display = t === 'Menjodohkan' ? 'block' : 'none';
        document.getElementById('essay-options').style.display = t === 'Essay' ? 'block' : 'none';
        document.querySelectorAll('.kunci-pg-container').forEach(el => el.style.display = t === 'PG' ? 'flex' : 'none');
        document.querySelectorAll('.kunci-pgk-container').forEach(el => el.style.display = t === 'PGK' ? 'flex' : 'none');
    }

    function openQuestionModal(editSoal = null, presetMapel = '', presetKelasKey = '', presetNomor = 1) {
        document.getElementById('form-tambah-soal').reset();
        document.getElementById('edit-soal-id').value = editSoal ? editSoal.id : '';
        document.getElementById('title-modal-soal').innerHTML = editSoal ? '<i class="fas fa-edit"></i> Edit Soal' : '<i class="fas fa-file-import"></i> Input Soal';
        document.getElementById('section-import-massal').style.display = editSoal ? 'none' : 'flex';

        const allowedMapel = adminFlag ? listMapel : listMapel.filter(m => userMapel.includes(m));
        const mSel = document.getElementById('soal-mapel');
        mSel.innerHTML = '<option value="" disabled selected>-- Pilih Mapel --</option>' +
            allowedMapel.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
        mSel.disabled = Boolean(editSoal || presetMapel);
        if (editSoal) mSel.value = editSoal.mataPelajaran;
        else if (presetMapel) mSel.value = presetMapel;

        const targetClasses = editSoal ? (editSoal.kelas || []) : (presetKelasKey ? presetKelasKey.split(',').map(x => x.trim()).filter(Boolean) : []);
        const kCont = document.getElementById('soal-kelas-container');
        kCont.innerHTML = listKelas.map(k => `<label><input type="checkbox" class="cb-soal-kelas" value="${esc(k)}" ${targetClasses.includes(k) ? 'checked' : ''} ${(editSoal || presetKelasKey) ? 'disabled' : ''}> ${esc(k)}</label>`).join('');
        const updLbl = () => {
            const cnt = kCont.querySelectorAll('.cb-soal-kelas:checked').length;
            document.getElementById('soal-kelas-label').innerText = cnt ? `${cnt} Kelas Dipilih` : '-- Pilih Kelas --';
        };
        kCont.querySelectorAll('.cb-soal-kelas').forEach(cb => cb.onchange = updLbl);
        updLbl();
        document.getElementById('group-soal-kelas').style.display = editSoal ? 'none' : 'block';

        document.getElementById('soal-media').style.display = 'block';
        document.getElementById('soal-media-url').style.display = 'none';
        document.querySelector('input[name="tipe_media_utama"][value="file"]').checked = true;
        document.getElementById('pasangan-container').innerHTML = '';

        if (editSoal) {
            document.getElementById('soal-nomor').value = editSoal.nomor_soal || 1;
            document.getElementById('soal-bobot').value = editSoal.bobot || 1;
            document.getElementById('soal-tipe').value = editSoal.tipe || 'PG';
            document.getElementById('soal-teks').value = editSoal.teks_soal || '';
            if (editSoal.media_soal?.url) {
                document.querySelector('input[name="tipe_media_utama"][value="url"]').checked = true;
                document.getElementById('soal-media').style.display = 'none';
                document.getElementById('soal-media-url').style.display = 'block';
                document.getElementById('soal-media-url').value = editSoal.media_soal.url;
            }
            if (editSoal.tipe === 'PG' || editSoal.tipe === 'PGK') {
                ['A', 'B', 'C', 'D', 'E'].forEach(k => {
                    document.getElementById(`soal-opsi-${k}`).value = editSoal.opsi?.[k] || '';
                    const om = editSoal.opsi_media?.[k];
                    if (om?.url) {
                        document.getElementById(`tipe-media-opsi-${k}`).value = 'url';
                        document.getElementById(`media-opsi-${k}`).style.display = 'none';
                        document.getElementById(`media-url-opsi-${k}`).style.display = 'block';
                        document.getElementById(`media-url-opsi-${k}`).value = om.url;
                    }
                });
                if (editSoal.tipe === 'PG') {
                    const rad = document.querySelector(`input[name="kunci-pg"][value="${String(editSoal.kunci_jawaban).toUpperCase()}"]`);
                    if (rad) rad.checked = true;
                } else {
                    const arr = Array.isArray(editSoal.kunci_jawaban) ? editSoal.kunci_jawaban : [];
                    document.querySelectorAll('.kunci-pgk').forEach(cb => { cb.checked = arr.includes(cb.value); });
                }
            } else if (editSoal.tipe === 'Menjodohkan') {
                (editSoal.pasangan || []).forEach(p => addPasanganRow(p.kiri, p.kanan));
            } else if (editSoal.tipe === 'Essay') {
                document.getElementById('soal-kunci-essay').value = editSoal.kunci_jawaban || '';
            }
        } else {
            document.getElementById('soal-nomor').value = presetNomor || 1;
            addPasanganRow('', '');
            addPasanganRow('', '');
        }
        syncSoalTypeUI();
        document.getElementById('modal-tambah-soal').style.display = 'flex';
    }

    // ------------------------------------------------------------------ RESULTS
    async function loadResults() {
        allResults = await CBT.api('/results');
        document.getElementById('stat-ujian').innerText = allResults.length;
        const grid = document.getElementById('grid-mapel-hasil');
        const summary = {};
        const chartData = {};
        allResults.forEach(h => {
            const key = `${h.mataPelajaran} - Kelas ${h.kelas}`;
            if (!summary[key]) summary[key] = { mapel: h.mataPelajaran, kelas: h.kelas, count: 0, total: 0 };
            summary[key].count++;
            summary[key].total += Number(h.skor || 0);
            chartData[h.mataPelajaran] = (chartData[h.mataPelajaran] || 0) + 1;
        });
        renderChart(chartData);

        const keys = Object.keys(summary);
        if (!keys.length) {
            grid.innerHTML = '<p style="grid-column:1/-1;text-align:center;color:var(--text-muted);padding:24px;">Belum ada data hasil ujian.</p>';
            return;
        }
        grid.innerHTML = keys.map(k => {
            const s = summary[k];
            const avg = s.count ? (s.total / s.count).toFixed(2) : '0.00';
            return `<div class="stat-card" style="border:1px solid var(--border-color);" data-open-hasil="${esc(s.mapel)}|||${esc(s.kelas)}">
                <div>
                    <p style="font-weight:800;color:var(--secondary);">${esc(k)}</p>
                    <div style="display:flex;gap:14px;margin-top:8px;font-size:0.85rem;">
                        <span style="color:var(--text-muted);"><i class="fas fa-users"></i> ${s.count} Siswa</span>
                        <span style="color:var(--success);font-weight:700;">Avg: ${avg}</span>
                    </div>
                </div>
                <div style="display:flex;gap:8px;align-items:center;">
                    <button type="button" class="btn-3d" style="background:#16a34a;padding:6px 10px;font-size:0.8rem;" data-dl-hasil="${esc(s.mapel)}|||${esc(s.kelas)}" title="Unduh Excel"><i class="fas fa-download"></i></button>
                    <i class="fas fa-folder-open" style="color:var(--success);font-size:1.5rem;"></i>
                </div>
            </div>`;
        }).join('');
        grid.querySelectorAll('[data-open-hasil]').forEach(el => el.onclick = () => {
            const [m, k] = el.dataset.openHasil.split('|||');
            currentHasil = { mapel: m, kelas: k };
            document.getElementById('label-mapel-detail').innerText = `HASIL: ${m} - KELAS ${k}`;
            window.location.hash = 'section-hasil-detail';
            renderDetailHasil();
        });
        grid.querySelectorAll('[data-dl-hasil]').forEach(btn => btn.onclick = async (e) => {
            e.stopPropagation();
            const [m, k] = btn.dataset.dlHasil.split('|||');
            await CBT.download(`/export/results?mapel=${encodeURIComponent(m)}&kelas=${encodeURIComponent(k)}`);
        });
    }

    function renderDetailHasil() {
        const tbody = document.querySelector('#table-hasil tbody');
        const rows = allResults.filter(h => h.mataPelajaran === currentHasil.mapel && h.kelas === currentHasil.kelas);
        if (!rows.length) {
            tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:20px;">Belum ada data hasil ujian.</td></tr>';
            return;
        }
        tbody.innerHTML = rows.map((h, i) => {
            const st = h.statusPelanggaran || 'NORMAL';
            const badgeCls = (st === 'DISKUALIFIKASI' || st === 'DIHENTIKAN PAKSA') ? 'badge-danger' : (st === 'WAKTU HABIS' ? 'badge-warning' : 'badge-success');
            const w = h.waktuSubmit ? new Date(h.waktuSubmit).toLocaleString('id-ID', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '-';
            return `<tr>
                <td>${i + 1}</td>
                <td><b>${esc(h.nama)}</b></td>
                <td><span style="color:var(--info);font-weight:700;">${esc(h.username)}</span></td>
                <td style="text-align:center;font-weight:800;font-size:1.05rem;">${h.skor}${h.dikoreksiManual ? ' <small style="color:var(--warning);">✎</small>' : ''}</td>
                <td style="text-align:center;"><span class="badge ${h.pelanggaran > 0 ? 'badge-danger' : 'badge-success'}">${h.pelanggaran}</span></td>
                <td style="text-align:center;"><span class="badge ${badgeCls}" style="cursor:pointer;" data-status-info="${esc(st)}|${h.pelanggaran}">${esc(st)}</span></td>
                <td style="text-align:center;font-size:0.84rem;">${esc(w)}</td>
                <td style="text-align:center;">
                    <div style="display:flex;gap:5px;justify-content:center;">
                        <button type="button" class="btn-3d" style="background:var(--info);padding:6px 10px;font-size:0.82rem;" data-detail-res="${h.id}" title="Koreksi & Detail"><i class="fas fa-eye"></i></button>
                        <button type="button" class="btn-3d" style="background:var(--danger);padding:6px 10px;font-size:0.82rem;" data-del-res="${h.id}" title="Hapus"><i class="fas fa-trash-alt"></i></button>
                    </div>
                </td>
            </tr>`;
        }).join('');
        tbody.querySelectorAll('[data-status-info]').forEach(el => el.onclick = () => {
            const [st, cnt] = el.dataset.statusInfo.split('|');
            CBT.customAlert(`Status ujian: ${st}\nTotal pelanggaran terdeteksi: ${cnt} kali.`, st === 'NORMAL' ? 'success' : 'warning', 'Detail Status Ujian');
        });
        tbody.querySelectorAll('[data-detail-res]').forEach(b => b.onclick = () => openResultDetailModal(b.dataset.detailRes));
        tbody.querySelectorAll('[data-del-res]').forEach(b => b.onclick = async () => {
            if (!(await CBT.customConfirm('Hapus hasil ujian siswa ini?', 'danger'))) return;
            await CBT.api('/results/' + b.dataset.delRes, { method: 'DELETE' });
            await loadResults();
            renderDetailHasil();
        });
    }

    async function openResultDetailModal(id) {
        const { result, questions } = await CBT.api('/results/' + id);
        document.getElementById('edit-id-hasil').value = result.id;
        document.getElementById('detail-nama-siswa').innerText = `${result.nama} (${result.username}) • ${result.mataPelajaran} - ${result.kelas}`;
        document.getElementById('edit-nilai-siswa').value = result.skor;
        const container = document.getElementById('container-jawaban-siswa');
        const answers = result.jawaban || {};
        const saved = result.nilaiPerSoal || {};

        let html = `<div style="padding:12px 14px;border-radius:10px;background:#f8fafc;border:1px solid var(--border-color);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
            <div><b>Koreksi Nilai Per Soal</b><div style="font-size:0.8rem;color:var(--text-muted);">Edit skor tiap soal lalu klik Simpan Penilaian (dihitung otomatis berdasarkan bobot).</div></div>
            <div style="display:flex;gap:10px;align-items:center;"><b>Nilai Akhir: <span id="per-soal-nilai-akhir">${result.skor}</span></b><button type="button" id="btn-simpan-semua-per-soal" class="btn-3d" style="background:var(--success);"><i class="fas fa-save"></i> Simpan Penilaian</button></div>
        </div>`;
        questions.forEach((q, i) => {
            const ans = answers[String(q.id)] ?? '-';
            const key = q.kunci_jawaban ?? (q.tipe === 'Menjodohkan' ? q.pasangan : '-');
            const val = saved[String(q.id)] !== undefined ? saved[String(q.id)] : 0;
            html += `<div style="border:1px solid var(--border-color);border-radius:10px;padding:14px;display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;">
                <div style="flex:1;min-width:240px;">
                    <div style="font-weight:800;margin-bottom:5px;">Soal ${i + 1} <span class="badge badge-info">${esc(q.tipe)}</span></div>
                    <div style="font-size:0.92rem;margin-bottom:8px;">${esc(q.teks_soal)}</div>
                    <div style="font-size:0.86rem;"><b>Jawaban Siswa:</b> ${esc(typeof ans === 'object' ? JSON.stringify(ans) : ans)}</div>
                    <div style="font-size:0.86rem;color:var(--success);"><b>Kunci:</b> ${esc(typeof key === 'object' ? JSON.stringify(key) : key)}</div>
                </div>
                <div style="min-width:140px;background:#f8fafc;padding:10px;border-radius:8px;text-align:center;">
                    <label style="font-size:0.78rem;font-weight:700;display:block;margin-bottom:5px;">Skor (maks ${q.bobot})</label>
                    <input type="number" class="input-text" data-score-soal="${q.id}" data-max="${q.bobot}" min="0" max="${q.bobot}" step="0.01" value="${val}" style="width:90px;margin:0 auto;text-align:center;font-weight:800;">
                </div>
            </div>`;
        });
        container.innerHTML = html;
        const recalc = () => {
            let totW = 0, got = 0;
            container.querySelectorAll('[data-score-soal]').forEach(inp => {
                const mx = Number(inp.dataset.max) || 1;
                const v = Math.min(mx, Math.max(0, Number(inp.value) || 0));
                totW += mx; got += v;
            });
            const f = totW ? Math.round((got / totW) * 10000) / 100 : 0;
            document.getElementById('per-soal-nilai-akhir').innerText = f;
            document.getElementById('edit-nilai-siswa').value = f;
        };
        container.querySelectorAll('[data-score-soal]').forEach(inp => inp.oninput = recalc);
        document.getElementById('btn-simpan-semua-per-soal').onclick = async () => {
            const nilaiPerSoal = {};
            container.querySelectorAll('[data-score-soal]').forEach(inp => {
                nilaiPerSoal[inp.dataset.scoreSoal] = Number(inp.value) || 0;
            });
            const res = await CBT.api(`/results/${result.id}/score`, { method: 'PUT', body: { nilaiPerSoal } });
            await loadResults();
            renderDetailHasil();
            await CBT.customAlert(`Penilaian per soal berhasil disimpan! Nilai akhir: ${res.score}`, 'success');
        };
        document.getElementById('modal-detail-jawaban').style.display = 'flex';
    }

    // ------------------------------------------------------------------ MONITORING & PROCTOR ALERTS
    async function loadMonitoring() {
        try {
            const [mon, evs] = await Promise.all([CBT.api('/monitor'), CBT.api('/security-events')]);
            document.getElementById('mon-active').innerText = mon.active_count;
            document.getElementById('mon-total').innerText = mon.total_attempts;
            document.getElementById('mon-submitted').innerText = mon.submitted_count;
            document.getElementById('monitor-active-list').innerHTML = mon.active.length
                ? mon.active.map(x => `<div style="border:1px solid var(--border-color);border-radius:10px;padding:12px;margin-bottom:8px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;">
                    <div><b>${esc(x.name)}</b> (${esc(x.username)}) • ${esc(x.kelas)}<div style="font-size:0.85rem;color:var(--text-muted);">${esc(x.mapel)} • Pelanggaran: ${x.pelanggaran}</div></div>
                    <span class="badge badge-info">Aktif</span>
                </div>`).join('')
                : '<p style="color:var(--text-muted);">Belum ada peserta yang sedang mengerjakan ujian.</p>';
            document.querySelector('#table-security-events tbody').innerHTML = evs.length
                ? evs.map(e => `<tr><td style="font-size:0.8rem;">${esc(new Date(e.created_at).toLocaleString('id-ID'))}</td><td><b>${esc(e.name)}</b> (${esc(e.username)})</td><td>${esc(e.kelas)}</td><td>${esc(e.mapel)}</td><td><span class="badge badge-danger">${esc(e.event_type)}</span></td><td>${esc(e.details)}</td></tr>`).join('')
                : '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);">Belum ada kejadian keamanan.</td></tr>';
        } catch (_) {}
    }

    function syncSecurityAlertVisibility() {
        const root = document.getElementById('cbt-security-alerts');
        const active = document.getElementById('section-soal')?.classList.contains('active');
        if (root) root.style.display = (active && root.children.length) ? 'flex' : 'none';
    }

    async function pollSecurityViolations() {
        try {
            const alerts = await CBT.api('/security/violations');
            const root = document.getElementById('cbt-security-alerts');
            if (!root) return;
            root.innerHTML = alerts.map(a => `
                <div style="background:#20283a;color:#fff;border:1px solid #475569;border-left:5px solid #ef4444;border-radius:14px;padding:14px 16px;box-shadow:0 15px 35px rgba(0,0,0,.3);">
                    <div style="font-weight:900;margin-bottom:4px;">⚠️ Pelanggaran Ujian (${a.count}/3)</div>
                    <div style="font-weight:800;color:#93c5fd;">${esc(a.nama)} (${esc(a.username)})</div>
                    <div style="font-size:0.82rem;color:#cbd5e1;margin-bottom:6px;">${esc(a.mataPelajaran)} • ${esc(a.kelas)}</div>
                    <div style="font-size:0.82rem;color:#fecaca;margin-bottom:10px;">${esc(a.reason)}</div>
                    <div style="display:flex;justify-content:space-between;align-items:center;background:#111827;border-radius:9px;padding:9px 12px;">
                        <span style="font-size:0.72rem;color:#94a3b8;">TOKEN PEMULIHAN</span>
                        <strong style="font-size:1.3rem;letter-spacing:4px;color:#34d399;">${esc(a.resumeToken || 'WAIT')}</strong>
                    </div>
                    <div style="display:flex;gap:8px;margin-top:10px;">
                        <button type="button" data-va="dismiss" data-vid="${a.id}" style="flex:1;padding:7px;border:1px solid #475569;border-radius:8px;background:#111827;color:#cbd5e1;font-weight:700;cursor:pointer;">Tutup</button>
                        <button type="button" data-va="disqualify" data-vid="${a.id}" style="flex:1;padding:7px;border:0;border-radius:8px;background:#dc2626;color:#fff;font-weight:700;cursor:pointer;">Hentikan Ujian</button>
                    </div>
                </div>`).join('');
            root.querySelectorAll('[data-va]').forEach(btn => btn.onclick = async () => {
                const action = btn.dataset.va;
                if (action === 'disqualify' && !(await CBT.customConfirm('Hentikan paksa ujian siswa ini?', 'danger', 'Diskualifikasi'))) return;
                await CBT.api(`/security/violations/${btn.dataset.vid}/action`, { method: 'POST', body: { action } });
                pollSecurityViolations();
            });
            syncSecurityAlertVisibility();
        } catch (_) {}
    }

    // ------------------------------------------------------------------ EVENTS
    function bindEvents() {
        document.getElementById('btn-logout').onclick = () => CBT.logout();
        window.addEventListener('hashchange', () => setSection(window.location.hash));
        window.addEventListener('cbt-theme-changed', () => renderChart(lastChartData));
        window.addEventListener('resize', () => renderChart(lastChartData));

        document.querySelectorAll('.toggle-accordion').forEach(acc => acc.onclick = () => {
            const target = document.getElementById(acc.dataset.target);
            if (!target) return;
            const hidden = target.style.display === 'none';
            target.style.display = hidden ? 'block' : 'none';
            const icon = acc.querySelector('i.fa-chevron-up, i.fa-chevron-down');
            if (icon) { icon.classList.toggle('fa-chevron-up', hidden); icon.classList.toggle('fa-chevron-down', !hidden); }
        });

        ['search-guru-id', 'search-guru-nama', 'search-guru-role', 'search-guru-detail',
         'search-gmail-email', 'search-gmail-nama', 'search-gmail-role',
         'search-siswa-nis', 'search-siswa-nama', 'search-siswa-role', 'search-siswa-kelas'].forEach(id => {
            document.getElementById(id)?.addEventListener('input', renderUsersTable);
        });

        document.getElementById('status-reg-all').onchange = async (e) => {
            await CBT.api('/master', { method: 'POST', body: { status_registrasi: e.target.checked } });
            await CBT.customAlert(`Registrasi ${e.target.checked ? 'DIBUKA' : 'DITUTUP'}.`, 'info');
        };

        document.getElementById('btn-open-data-master').onclick = () => { editMasterMode = false; renderMasterModal(); document.getElementById('modal-data-master').style.display = 'flex'; };
        document.getElementById('close-modal-data-master').onclick = () => { document.getElementById('modal-data-master').style.display = 'none'; };
        document.getElementById('btn-edit-master-mode').onclick = () => { editMasterMode = !editMasterMode; renderMasterModal(); };
        document.getElementById('btn-add-master').onclick = async () => {
            const type = document.getElementById('input-master-type').value;
            const value = document.getElementById('input-master-name').value.trim();
            if (!value) return;
            await CBT.api('/master', { method: 'POST', body: { type, value } });
            document.getElementById('input-master-name').value = '';
            await loadMaster();
        };

        document.getElementById('btn-download-pengguna').onclick = () => CBT.download('/export/users?mode=simple');
        document.getElementById('btn-download-semua-akun').onclick = () => CBT.download('/export/users?mode=full');
        document.getElementById('btn-download-semua-soal').onclick = () => CBT.download('/export/questions');
        document.getElementById('btn-download-excel-hasil').onclick = () => CBT.download(`/export/results?mapel=${encodeURIComponent(currentHasil.mapel)}&kelas=${encodeURIComponent(currentHasil.kelas)}`);

        document.getElementById('btn-hapus-semua-hasil').onclick = async () => {
            if (!(await CBT.customConfirm(`Kosongkan SEMUA hasil ujian ${currentHasil.mapel} (${currentHasil.kelas})?`, 'danger'))) return;
            await CBT.api('/results/clear', { method: 'POST', body: currentHasil });
            await loadResults();
            window.location.hash = 'section-hasil';
        };

        document.getElementById('btn-simpan-nilai-baru').onclick = async () => {
            const id = document.getElementById('edit-id-hasil').value;
            const skor = Number(document.getElementById('edit-nilai-siswa').value) || 0;
            await CBT.api(`/results/${id}/score`, { method: 'PUT', body: { skor } });
            await loadResults();
            renderDetailHasil();
            document.getElementById('modal-detail-jawaban').style.display = 'none';
            await CBT.customAlert('Nilai akhir berhasil diperbarui!', 'success');
        };

        document.getElementById('close-modal-edit-akun').onclick = () => { document.getElementById('modal-edit-akun').style.display = 'none'; };
        document.getElementById('btn-add-custom-role').onclick = () => {
            const inp = document.getElementById('input-custom-role');
            const val = inp.value.trim().toLowerCase();
            if (!val) return;
            const cont = document.getElementById('edit-role-container');
            const lbl = document.createElement('label');
            lbl.innerHTML = `<input type="checkbox" class="edit-role-cb" value="${esc(val)}" checked> ${esc(val)}`;
            cont.appendChild(lbl);
            inp.value = '';
        };
        document.getElementById('btn-save-edit-akun').onclick = async () => {
            const uid = document.getElementById('edit-uid').value;
            const nama = document.getElementById('edit-nama').value.trim();
            const username = document.getElementById('edit-username').value.trim().toLowerCase();
            const password = document.getElementById('edit-login-password').value;
            const confirmPw = document.getElementById('edit-login-password-confirm').value;
            if (password && password !== confirmPw) return CBT.customAlert('Konfirmasi password tidak sama.', 'error');
            const roles = Array.from(document.querySelectorAll('.edit-role-cb:checked')).map(c => c.value);
            const hasGuru = roles.includes('guru') || roles.some(r => r !== 'siswa' && r !== 'admin');
            const mapel = Array.from(document.querySelectorAll('.edit-mp-cb:checked')).map(c => c.value);
            const kelas = hasGuru
                ? Array.from(document.querySelectorAll('.edit-kg-cb:checked')).map(c => c.value)
                : Array.from(document.querySelectorAll('.edit-ks-cb:checked')).map(c => c.value);
            try {
                await CBT.api('/users/' + uid, { method: 'PUT', body: { nama, username, password, role: roles, mapel, kelas } });
                document.getElementById('modal-edit-akun').style.display = 'none';
                await loadUsers();
                await CBT.customAlert('Akun pengguna berhasil diperbarui!', 'success');
            } catch (e) { await CBT.customAlert(e.message, 'error'); }
        };

        document.getElementById('btn-back-mapel-list').onclick = () => {
            document.getElementById('view-soal-list').style.display = 'none';
            document.getElementById('view-summary-bank-soal').style.display = 'block';
            loadSummary();
        };
        document.getElementById('btn-tambah-langsung').onclick = () => openQuestionModal(null, '', '', 1);
        document.getElementById('btn-tambah-dalam-paket').onclick = () => openQuestionModal(null, currentPkg.mapel, currentPkg.kelasKey, currentPkg.questions.length + 1);
        document.getElementById('soal-tipe').onchange = syncSoalTypeUI;
        document.getElementById('btn-tambah-pasangan').onclick = () => addPasanganRow('', '');
        document.querySelectorAll('input[name="tipe_media_utama"]').forEach(r => r.onchange = () => {
            const v = document.querySelector('input[name="tipe_media_utama"]:checked').value;
            document.getElementById('soal-media').style.display = v === 'file' ? 'block' : 'none';
            document.getElementById('soal-media-url').style.display = v === 'url' ? 'block' : 'none';
        });

        document.getElementById('btn-dl-tpl-excel').onclick = () => CBT.download('/templates/questions/excel');
        document.getElementById('btn-dl-tpl-word').onclick = () => CBT.download('/templates/questions/word');
        document.getElementById('btn-import-gdrive').onclick = () => CBT.customAlert('Import langsung dari Google Drive membutuhkan koneksi internet. Dalam mode Offline LAN, silakan gunakan tombol Excel/Word di sebelahnya lalu Upload file (.xlsx / .docx).', 'info', 'Mode Offline LAN');

        document.getElementById('upload-excel-soal').onchange = async (e) => {
            const file = e.target.files[0];
            if (!file) return;
            const mapel = document.getElementById('soal-mapel').value;
            const kelas = Array.from(document.querySelectorAll('.cb-soal-kelas:checked')).map(c => c.value);
            if (!mapel) { e.target.value = ''; return CBT.customAlert('Pilih Mata Pelajaran terlebih dahulu!', 'warning'); }
            try {
                const buf = await file.arrayBuffer();
                const headers = { 'X-Filename': file.name, 'X-Mapel': mapel, 'X-Kelas': JSON.stringify(kelas), 'Content-Type': 'application/octet-stream' };
                const tok = CBT.getToken();
                if (tok) headers['X-CBT-Session'] = tok;
                const res = await fetch('/api/questions/import', { method: 'POST', credentials: 'same-origin', headers, body: buf });
                const data = await res.json();
                if (!res.ok) throw new Error(data.error || 'Import gagal.');
                document.getElementById('modal-tambah-soal').style.display = 'none';
                await loadSummary();
                await openPackageDetail(data.mapel, data.kelasKey);
                await CBT.customAlert(`Sukses! ${data.imported} soal berhasil diimpor.`, 'success');
            } catch (err) {
                await CBT.customAlert('Gagal mengimpor file: ' + err.message, 'error');
            } finally { e.target.value = ''; }
        };

        document.getElementById('form-tambah-soal').onsubmit = async (e) => {
            e.preventDefault();
            const btn = document.getElementById('btn-submit-soal');
            const orig = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Menyimpan...';
            try {
                const editId = document.getElementById('edit-soal-id').value;
                const mapel = document.getElementById('soal-mapel').value;
                const kelas = Array.from(document.querySelectorAll('.cb-soal-kelas:checked')).map(c => c.value);
                const tipe = document.getElementById('soal-tipe').value;
                const teks_soal = document.getElementById('soal-teks').value.trim();
                const nomor_soal = Number(document.getElementById('soal-nomor').value) || 1;
                const bobot = Number(document.getElementById('soal-bobot').value) || 1;
                if (!mapel) throw new Error('Pilih Mata Pelajaran terlebih dahulu.');

                let media_soal = null;
                const mMode = document.querySelector('input[name="tipe_media_utama"]:checked').value;
                if (mMode === 'file') {
                    const f = document.getElementById('soal-media').files[0];
                    if (f) media_soal = await CBT.uploadMedia(f);
                } else {
                    const u = document.getElementById('soal-media-url').value.trim();
                    if (u) media_soal = { url: u, type: /\.(mp4|webm|mov)/i.test(u) ? 'video' : (/\.(mp3|wav|ogg)/i.test(u) ? 'audio' : 'image') };
                }

                const payload = { mataPelajaran: mapel, kelas, nomor_soal, bobot, tipe, teks_soal, media_soal };
                if (tipe === 'PG' || tipe === 'PGK') {
                    const opsi = {};
                    const opsi_media = {};
                    for (const k of ['A', 'B', 'C', 'D', 'E']) {
                        opsi[k] = document.getElementById(`soal-opsi-${k}`).value;
                        const omMode = document.getElementById(`tipe-media-opsi-${k}`).value;
                        if (omMode === 'file') {
                            const f = document.getElementById(`media-opsi-${k}`).files[0];
                            if (f) opsi_media[k] = await CBT.uploadMedia(f);
                        } else {
                            const u = document.getElementById(`media-url-opsi-${k}`).value.trim();
                            if (u) opsi_media[k] = { url: u, type: 'image' };
                        }
                    }
                    payload.opsi = opsi;
                    payload.opsi_media = opsi_media;
                    if (tipe === 'PG') {
                        const r = document.querySelector('input[name="kunci-pg"]:checked');
                        if (!r) throw new Error('Pilih kunci jawaban untuk PG!');
                        payload.kunci_jawaban = r.value;
                    } else {
                        const arr = Array.from(document.querySelectorAll('.kunci-pgk:checked')).map(c => c.value);
                        if (!arr.length) throw new Error('Pilih minimal satu kunci jawaban untuk PGK!');
                        payload.kunci_jawaban = arr;
                    }
                } else if (tipe === 'Menjodohkan') {
                    const pasangan = [];
                    document.querySelectorAll('.pasangan-item').forEach((row, i) => {
                        const kiri = row.querySelector('.m-kiri').value.trim();
                        const kanan = row.querySelector('.m-kanan').value.trim();
                        if (kiri && kanan) pasangan.push({ kiri, kanan, nomor_kanan: String(i + 1) });
                    });
                    if (!pasangan.length) throw new Error('Tambahkan minimal satu pasangan Menjodohkan.');
                    payload.pasangan = pasangan;
                } else {
                    payload.kunci_jawaban = document.getElementById('soal-kunci-essay').value.trim();
                }

                if (editId) {
                    await CBT.api('/questions/' + editId, { method: 'PUT', body: payload });
                } else {
                    await CBT.api('/questions', { method: 'POST', body: payload });
                }
                document.getElementById('modal-tambah-soal').style.display = 'none';
                await loadSummary();
                if (document.getElementById('view-soal-list').style.display === 'block') {
                    await openPackageDetail(currentPkg.mapel, currentPkg.kelasKey);
                }
                await CBT.customAlert('Soal berhasil disimpan!', 'success');
            } catch (err) {
                await CBT.customAlert(err.message, 'error');
            } finally {
                btn.disabled = false;
                btn.innerHTML = orig;
            }
        };

        document.getElementById('btn-open-bobot-massal').onclick = () => { document.getElementById('modal-atur-bobot-massal').style.display = 'flex'; };
        document.getElementById('btn-simpan-bobot-massal').onclick = async () => {
            const body = {
                mapel: currentPkg.mapel, kelasKey: currentPkg.kelasKey,
                PG: Number(document.getElementById('mass-bobot-pg').value) || 1,
                PGK: Number(document.getElementById('mass-bobot-pgk').value) || 1,
                Menjodohkan: Number(document.getElementById('mass-bobot-jodoh').value) || 1,
                Essay: Number(document.getElementById('mass-bobot-essay').value) || 1,
            };
            const res = await CBT.api('/questions/bulk-weight', { method: 'POST', body });
            document.getElementById('modal-atur-bobot-massal').style.display = 'none';
            await openPackageDetail(currentPkg.mapel, currentPkg.kelasKey);
            await CBT.customAlert(`${res.updated} soal berhasil diperbarui bobotnya!`, 'success');
        };

        document.getElementById('btn-edit-kelas-sasaran').onclick = () => {
            const cur = currentPkg.kelasKey.split(',').map(x => x.trim()).filter(Boolean);
            buildCheckGroup('edit-bs-new-kelas-container', 'edit-bs-k-cb', 'edit-bs-k-all', listKelas, cur);
            document.getElementById('modal-edit-bank-soal').style.display = 'flex';
        };
        document.getElementById('btn-simpan-pindah-bs').onclick = async () => {
            const newKelas = Array.from(document.querySelectorAll('.edit-bs-k-cb:checked')).map(c => c.value);
            if (!newKelas.length) return CBT.customAlert('Pilih minimal 1 kelas.', 'warning');
            await CBT.api('/questions/bulk-classes', { method: 'POST', body: { mapel: currentPkg.mapel, oldKelasKey: currentPkg.kelasKey, newKelas } });
            document.getElementById('modal-edit-bank-soal').style.display = 'none';
            const nk = [...newKelas].sort().join(', ');
            await loadSummary();
            await openPackageDetail(currentPkg.mapel, nk);
            await CBT.customAlert('Kelas sasaran berhasil diperbarui!', 'success');
        };

        document.getElementById('btn-mode-siswa').onclick = () => {
            document.getElementById('simulasi-mapel').innerHTML = listMapel.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
            document.getElementById('simulasi-kelas').innerHTML = listKelas.map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join('');
            document.getElementById('modal-simulasi-siswa').style.display = 'flex';
        };
        document.getElementById('btn-mulai-simulasi').onclick = () => {
            const m = document.getElementById('simulasi-mapel').value;
            const k = document.getElementById('simulasi-kelas').value;
            window.location.href = `/attempt?preview=1&mapel=${encodeURIComponent(m)}&kelas=${encodeURIComponent(k)}`;
        };
    }

    async function init() {
        CBT.initTheme(['btn-global-dark-mode']);
        CBT.initClock();
        buildOptionInputs();
        bindEvents();
        try {
            const res = await CBT.api('/me');
            if (!res.user || !CBT.isStaff(res.user)) {
                window.location.replace(res.user ? '/attempt' : '/');
                return;
            }
            me = res.user;
            adminFlag = CBT.isAdmin(me);
            guruFlag = CBT.isGuru(me);
            userMapel = me.mapel || [];
            applyGreeting();
            CBT.bindAkunSaya(() => me, (u) => { me = u; applyGreeting(); });

            if (adminFlag) {
                document.getElementById('btn-download-semua-soal').style.display = 'inline-flex';
            } else {
                document.getElementById('pill-pengguna').style.display = 'none';
                document.getElementById('menu-pengguna').style.display = 'none';
                document.getElementById('btn-open-data-master').style.display = 'none';
            }

            await Promise.all([loadMaster(), loadSummary(), loadResults(), adminFlag ? loadUsers() : Promise.resolve()]);
            setSection(window.location.hash || '#section-beranda');
            pollSecurityViolations();
            alertTimer = setInterval(pollSecurityViolations, 3000);
        } catch (err) {
            window.location.replace('/');
        }
    }

    document.addEventListener('DOMContentLoaded', init);
})();
