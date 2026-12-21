/* CBT-SMAICH Offline LAN — Exam Attempt Controller (Full Online Feature Parity) */
(function () {
    const esc = CBT.esc;
    const state = {
        user: null,
        isPrivileged: false,
        previewMode: false,
        attemptId: null,
        mapel: '',
        kelas: '',
        questions: [],
        currentIndex: 0,
        answers: {},
        ragu: {},
        durasiDetik: 0,
        timerInterval: null,
        saveTimer: null,
        pelanggaran: 0,
        maxPelanggaran: 3,
        isExamActive: false,
        pendingViolationId: null,
        violationPollTimer: null,
        lastViolationAt: 0,
    };

    const urlParams = new URLSearchParams(window.location.search);
    const urlMapel = urlParams.get('mapel');
    const urlKelas = urlParams.get('kelas');
    const isLinkMode = Boolean(urlMapel || urlKelas);
    const wantPreview = urlParams.get('preview') === '1';

    function localKey() {
        return `cbt_ans_${state.user?.id || '0'}_${state.mapel}_${state.kelas}`;
    }

    function saveLocal() {
        if (!state.user || !state.mapel || state.previewMode) return;
        try {
            localStorage.setItem(localKey(), JSON.stringify({ answers: state.answers, ragu: state.ragu }));
        } catch (_) {}
    }

    function scheduleServerSave() {
        if (state.previewMode || !state.attemptId) return;
        saveLocal();
        const ind = document.getElementById('autosave-indicator');
        if (ind) ind.textContent = 'Menyimpan ke server...';
        if (state.saveTimer) clearTimeout(state.saveTimer);
        state.saveTimer = setTimeout(async () => {
            try {
                await CBT.api('/attempt/save', {
                    method: 'POST',
                    body: { attempt_id: state.attemptId, answers: state.answers, ragu: state.ragu },
                });
                if (ind) ind.textContent = 'Tersimpan otomatis di server ✓';
            } catch (_) {
                if (ind) ind.textContent = 'Tersimpan lokal (menunggu jaringan)';
            }
        }, 400);
    }

    // ------------------------------------------------------------------ WATERMARK

    // NETWORK_RECOVERY_V2
    window.addEventListener('offline', () => {
        if (!state.isExamActive || state.isPrivileged || state.previewMode) return;

        saveLocal();

        const ind = document.getElementById('autosave-indicator');
        if (ind) ind.textContent = 'Offline - Jawaban tersimpan lokal';
    });

    window.addEventListener('online', () => {
        if (!state.isExamActive || state.isPrivileged ||
            state.previewMode || !state.attemptId) return;

        const ind = document.getElementById('autosave-indicator');
        if (ind) ind.textContent = 'Jaringan kembali - menyinkronkan...';

        scheduleServerSave();
    });

    function createWatermark(nama, username) {
        const id = 'cbt-secure-watermark';
        const make = () => {
            if (document.getElementById(id)) return;
            const div = document.createElement('div');
            div.id = id;
            div.style.cssText = 'position:fixed;top:0;left:0;width:200vw;height:200vh;pointer-events:none;z-index:99999;opacity:0.11;background-repeat:repeat;';
            const canvas = document.createElement('canvas');
            canvas.width = 300; canvas.height = 180;
            const ctx = canvas.getContext('2d');
            ctx.translate(150, 90);
            ctx.rotate(-Math.PI / 6);
            ctx.font = 'bold 15px system-ui, sans-serif';
            ctx.fillStyle = '#0f172a';
            ctx.textAlign = 'center';
            ctx.fillText(nama, 0, -15);
            ctx.fillText(`NIS: ${username}`, 0, 5);
            ctx.fillText('CBT SMAICH', 0, 25);
            div.style.backgroundImage = `url(${canvas.toDataURL('image/png')})`;
            document.body.appendChild(div);
        };
        make();
        new MutationObserver(make).observe(document.body, { childList: true });
    }

    // ------------------------------------------------------------------ SECURITY
    function openFullscreen() {
        if (state.isPrivileged) return;
        const el = document.documentElement;
        if (el.requestFullscreen) el.requestFullscreen().catch(() => {});
        else if (el.webkitRequestFullscreen) el.webkitRequestFullscreen();
    }

    function closeFullscreen() {
        if (document.fullscreenElement && document.exitFullscreen) {
            document.exitFullscreen().catch(() => {});
        }
    }

    function initGlobalSecurity() {
        document.addEventListener('contextmenu', (e) => { if (!state.isPrivileged) e.preventDefault(); });
        ['copy', 'cut', 'paste', 'selectstart', 'dragstart'].forEach(evt => {
            document.addEventListener(evt, (e) => {
                if (!state.isPrivileged && e.target.tagName !== 'INPUT' && e.target.tagName !== 'TEXTAREA') e.preventDefault();
            });
        });
        document.addEventListener('keydown', (e) => {
            if (state.isPrivileged) return;
            const k = String(e.key || '').toLowerCase();
            const blocked = k === 'f12' || k === 'printscreen' ||
                (e.ctrlKey && ['c', 'v', 'x', 'u', 'p', 's', 'a', 'f'].includes(k)) ||
                (e.ctrlKey && e.shiftKey && ['i', 'j', 'c', 's'].includes(k)) ||
                (e.metaKey && e.shiftKey && k === 's');
            if (blocked) {
                e.preventDefault();
                if (k === 'printscreen' || (e.metaKey && e.shiftKey && k === 's')) {
                    reportViolation('Percobaan Screenshot / PrintScreen terdeteksi!', 'window_blur');
                }
            }
        });
        history.pushState(null, null, window.location.href);
        window.onpopstate = () => {
            history.pushState(null, null, window.location.href);
            if (state.isExamActive) {
                CBT.customAlert('Navigasi Kembali dinonaktifkan selama ujian. Gunakan tombol navigasi soal.', 'warning', 'UJIAN SEDANG BERLANGSUNG');
            }
        };
        window.addEventListener('beforeunload', (e) => {
            if (state.isExamActive && !state.isPrivileged) {
                e.preventDefault();
                e.returnValue = 'Ujian sedang berlangsung!';
                return e.returnValue;
            }
        });
    }

    function startStrictExamMode() {
        if (state.isPrivileged || state.previewMode) return;
        document.addEventListener('visibilitychange', () => {
            if (document.hidden && state.isExamActive) {
                reportViolation('Sistem mendeteksi Anda membuka tab atau aplikasi lain!', 'tab_hidden');
            }
        });
        document.addEventListener('fullscreenchange', () => {
            if (!document.fullscreenElement && state.isExamActive) {
                reportViolation('Mode Layar Penuh (Fullscreen) dimatikan!', 'fullscreen_exit');
            }
        });
    }

    async function reportViolation(reason, eventType = 'tab_hidden') {
        if (!state.isExamActive || state.isPrivileged || state.previewMode || state.pendingViolationId) return;
        const now = Date.now();
        if (now - state.lastViolationAt < 1500) return;
        state.lastViolationAt = now;

        const lock = document.getElementById('cbt-security-lock');
        const stEl = document.getElementById('cbt-security-status');
        const tokInput = document.getElementById('cbt-security-token');
        const resumeBtn = document.getElementById('cbt-security-resume');

        document.getElementById('cbt-security-student').innerText = `${state.user.nama} (${state.user.username})`;
        document.getElementById('cbt-security-reason').innerText = reason;
        tokInput.value = '';
        tokInput.disabled = true;
        resumeBtn.disabled = true;
        stEl.innerText = 'Mengirim laporan pelanggaran ke dashboard pengawas...';
        lock.style.display = 'flex';
        document.body.classList.add('cbt-security-blurred');

        try {
            const res = await CBT.api('/security/violations', {
                method: 'POST',
                body: {
                    attempt_id: state.attemptId,
                    mataPelajaran: state.mapel,
                    kelas: state.kelas,
                    reason,
                    event_type: eventType,
                },
            });
            state.pelanggaran = res.count || (state.pelanggaran + 1);
            document.getElementById('violation-count').innerText = state.pelanggaran;

            if (state.pelanggaran >= state.maxPelanggaran) {
                state.isExamActive = false;
                lock.style.display = 'none';
                document.body.classList.remove('cbt-security-blurred');
                await CBT.customAlert(`Ujian dihentikan karena mencapai batas maksimal ${state.maxPelanggaran} kali pelanggaran.\n\nAlasan terakhir: ${reason}`, 'error', 'DISKUALIFIKASI');
                finishExam('DISKUALIFIKASI');
                return;
            }
            state.pendingViolationId = res.id;
            stEl.innerText = 'Menunggu pengawas membuka Bank Soal untuk menerbitkan token pemulihan...';
            if (state.violationPollTimer) clearInterval(state.violationPollTimer);
            state.violationPollTimer = setInterval(async () => {
                if (!state.pendingViolationId) return;
                try {
                    const check = await CBT.api(`/security/violations/${state.pendingViolationId}`);
                    if (check.status === 'disqualified') {
                        clearInterval(state.violationPollTimer);
                        state.pendingViolationId = null;
                        state.isExamActive = false;
                        stEl.innerText = 'Ujian dihentikan paksa oleh pengawas.';
                        tokInput.disabled = true;
                        resumeBtn.disabled = true;
                        setTimeout(() => finishExam('DIHENTIKAN PAKSA'), 1200);
                    } else if (check.status === 'ready' && check.hasToken) {
                        tokInput.disabled = false;
                        resumeBtn.disabled = false;
                        stEl.innerText = 'Token sudah diterbitkan! Masukkan 6 digit token dari pengawas.';
                        tokInput.focus();
                    }
                } catch (_) {}
            }, 2000);
        } catch (err) {
            stEl.innerText = 'Gagal mengirim laporan ke server lokal: ' + err.message;
        }
    }

    document.getElementById('cbt-security-resume').addEventListener('click', async () => {
        if (!state.pendingViolationId) return;
        const tok = document.getElementById('cbt-security-token').value.trim().toUpperCase();
        const stEl = document.getElementById('cbt-security-status');
        try {
            await CBT.api(`/security/violations/${state.pendingViolationId}/resume`, {
                method: 'POST',
                body: { token: tok },
            });
            clearInterval(state.violationPollTimer);
            state.pendingViolationId = null;
            document.getElementById('cbt-security-lock').style.display = 'none';
            document.body.classList.remove('cbt-security-blurred');
            openFullscreen();
            CBT.customAlert('Token diterima. Ujian dapat dilanjutkan.', 'success', 'UJIAN DILANJUTKAN');
        } catch (err) {
            stEl.innerText = err.message;
        }
    });

    // ------------------------------------------------------------------ RENDERING
    function renderMediaHtml(m, maxH = 380) {
        if (!m) return '';
        const url = typeof m === 'object' ? m.url : m;
        const type = typeof m === 'object' ? (m.type || 'image') : 'image';
        if (!url) return '';
        if (type === 'video') return `<video src="${esc(url)}" controls controlsList="nodownload" style="max-width:100%;max-height:${maxH}px;border-radius:8px;margin:10px auto;display:block;"></video>`;
        if (type === 'audio') return `<audio src="${esc(url)}" controls controlsList="nodownload" style="width:100%;margin:10px 0;"></audio>`;
        return `<img src="${esc(url)}" style="max-width:100%;max-height:${maxH}px;object-fit:contain;border-radius:8px;border:1px solid var(--border-color);margin:10px auto;">`;
    }

    function isAnswered(s) {
        const ans = state.answers[String(s.id)];
        const t = String(s.tipe || 'PG').toUpperCase();
        if (t === 'PG') return Boolean(ans);
        if (t === 'PGK') return Array.isArray(ans) && ans.length > 0;
        if (t === 'MENJODOHKAN') return ans && typeof ans === 'object' && Object.values(ans).some(v => v && String(v).trim() !== '');
        return Boolean(ans && String(ans).trim() !== '');
    }

    function renderNav() {
        const grid = document.getElementById('grid-nav-soal');
        grid.innerHTML = state.questions.map((s, idx) => {
            const cls = `q-box ${isAnswered(s) ? 'filled' : ''} ${state.ragu[String(s.id)] ? 'ragu' : ''} ${state.currentIndex === idx ? 'active' : ''}`;
            return `<button type="button" class="${cls}" data-idx="${idx}">${idx + 1}</button>`;
        }).join('');
        grid.querySelectorAll('button').forEach(btn => btn.onclick = () => {
            showQuestion(Number(btn.dataset.idx));
            document.getElementById('sidebar-nav').classList.remove('open');
            document.getElementById('overlay-sidebar').style.display = 'none';
        });
    }

    function showQuestion(idx) {
        if (idx < 0 || idx >= state.questions.length) return;
        state.currentIndex = idx;
        const s = state.questions[idx];
        const qid = String(s.id);
        const tipe = String(s.tipe || 'PG').toUpperCase();
        document.getElementById('current-q-num').innerText = idx + 1;
        document.getElementById('badge-tipe-soal').innerText = tipe;

        const cont = document.getElementById('soal-content');
        let html = `<div style="font-size:1.1rem;line-height:1.65;margin-bottom:14px;color:var(--text-main);">${esc(s.teks_soal).replace(/\n/g, '<br>')}</div>`;
        html += renderMediaHtml(s.media_soal);

        if (tipe === 'PG') {
            html += `<div style="display:flex;flex-direction:column;gap:8px;margin-top:14px;">`;
            ['A', 'B', 'C', 'D', 'E'].forEach(k => {
                const txt = s.opsi?.[k] || '';
                const om = s.opsi_media?.[k];
                if (!txt && !om) return;
                const chk = state.answers[qid] === k ? 'checked' : '';
                html += `<label class="option-label ${chk ? 'selected' : ''}">
                    <input type="radio" name="ans_pg" value="${k}" ${chk} style="margin-top:4px;transform:scale(1.2);">
                    <span style="flex:1;"><b>${k}.</b> ${esc(txt)}${renderMediaHtml(om, 160)}</span>
                </label>`;
            });
            html += `</div>`;
        } else if (tipe === 'PGK') {
            const arr = Array.isArray(state.answers[qid]) ? state.answers[qid] : [];
            html += `<div style="font-size:0.86rem;color:var(--info);font-weight:700;margin-bottom:10px;"><i class="fas fa-info-circle"></i> Pilih satu atau lebih jawaban yang benar.</div><div style="display:flex;flex-direction:column;gap:8px;">`;
            ['A', 'B', 'C', 'D', 'E'].forEach(k => {
                const txt = s.opsi?.[k] || '';
                const om = s.opsi_media?.[k];
                if (!txt && !om) return;
                const chk = arr.includes(k) ? 'checked' : '';
                html += `<label class="option-label ${chk ? 'selected' : ''}">
                    <input type="checkbox" name="ans_pgk" value="${k}" ${chk} style="margin-top:4px;transform:scale(1.25);">
                    <span style="flex:1;"><b>${k}.</b> ${esc(txt)}${renderMediaHtml(om, 160)}</span>
                </label>`;
            });
            html += `</div>`;
        } else if (tipe === 'MENJODOHKAN') {
            const kiriList = s.matching_kiri || [];
            const kananList = s.matching_kanan || [];
            const ansObj = (state.answers[qid] && typeof state.answers[qid] === 'object') ? state.answers[qid] : {};

            html += `<div style="font-size:0.9rem;color:var(--warning);font-weight:700;margin-bottom:12px;">Cocokkan setiap pernyataan kiri dengan satu pasangan kanan.</div>
            <div class="matching-grid" style="display:grid;grid-template-columns:minmax(0,1fr) 70px minmax(0,1.2fr);border:1px solid #cbd5e1;border-radius:12px;overflow:hidden;background:#fff;">
                <div style="padding:11px 14px;background:#eff6ff;font-weight:800;color:#1e3a8a;">Pernyataan</div>
                <div style="padding:11px 6px;background:#f8fafc;"></div>
                <div style="padding:11px 14px;background:#eff6ff;font-weight:800;color:#1e3a8a;">Pilih Pasangan</div>`;
            kiriList.forEach((kiri, i) => {
                const selected = ansObj[kiri] || '';
                const usedElsewhere = new Set(Object.entries(ansObj).filter(([k, v]) => k !== kiri && v).map(([, v]) => v));
                const opts = `<option value="">-- Pilih Pasangan --</option>` + kananList.map(opt => {
                    const dis = usedElsewhere.has(opt.text) && opt.text !== selected ? 'disabled' : '';
                    return `<option value="${esc(opt.text)}" ${selected === opt.text ? 'selected' : ''} ${dis}>${esc(opt.nomor)}. ${esc(opt.text)}</option>`;
                }).join('');
                html += `<div class="matching-left" style="padding:12px 14px;border-top:1px solid #e2e8f0;display:flex;align-items:center;gap:10px;">
                    <span style="min-width:30px;height:30px;border-radius:8px;background:#0ea5e9;color:#fff;font-weight:800;display:inline-flex;align-items:center;justify-content:center;">${i + 1}</span>
                    <span style="font-weight:600;">${esc(kiri)}</span>
                </div>
                <div class="matching-arrow" style="border-top:1px solid #e2e8f0;display:flex;align-items:center;justify-content:center;color:#94a3b8;background:#f8fafc;"><i class="fas fa-arrow-right"></i></div>
                <div class="matching-right" style="padding:10px 12px;border-top:1px solid #e2e8f0;">
                    <select class="input-text select-jodoh" data-kiri="${esc(kiri)}" style="border:2px solid #22c55e;font-weight:600;">${opts}</select>
                </div>`;
            });
            html += `</div>`;
            if (kananList.length) {
                html += `<div style="margin-top:12px;padding:10px 12px;border:1px dashed #94a3b8;border-radius:10px;font-size:0.84rem;color:var(--text-muted);"><b>Daftar pilihan:</b> ${kananList.map(o => `<span style="display:inline-block;margin:3px 4px 0 0;padding:3px 9px;border-radius:999px;background:#e2e8f0;color:#1e293b;">${esc(o.nomor)}. ${esc(o.text)}</span>`).join('')}</div>`;
            }
        } else {
            html += `<textarea id="essay-ans" class="input-text" rows="6" placeholder="Ketik jawaban uraian Anda di sini...">${esc(state.answers[qid] || '')}</textarea>`;
        }

        cont.innerHTML = html;

        if (tipe === 'PG') {
            cont.querySelectorAll('input[name="ans_pg"]').forEach(r => r.onchange = (e) => {
                state.answers[qid] = e.target.value;
                cont.querySelectorAll('.option-label').forEach(l => l.classList.remove('selected'));
                e.target.closest('.option-label').classList.add('selected');
                scheduleServerSave(); renderNav();
            });
        } else if (tipe === 'PGK') {
            cont.querySelectorAll('input[name="ans_pgk"]').forEach(cb => cb.onchange = (e) => {
                let arr = Array.isArray(state.answers[qid]) ? [...state.answers[qid]] : [];
                if (e.target.checked) { if (!arr.includes(e.target.value)) arr.push(e.target.value); e.target.closest('.option-label').classList.add('selected'); }
                else { arr = arr.filter(x => x !== e.target.value); e.target.closest('.option-label').classList.remove('selected'); }
                state.answers[qid] = arr;
                scheduleServerSave(); renderNav();
            });
        } else if (tipe === 'MENJODOHKAN') {
            cont.querySelectorAll('.select-jodoh').forEach(sel => sel.onchange = (e) => {
                const obj = (state.answers[qid] && typeof state.answers[qid] === 'object') ? { ...state.answers[qid] } : {};
                obj[e.target.dataset.kiri] = e.target.value;
                state.answers[qid] = obj;
                scheduleServerSave();
                showQuestion(idx);
            });
        } else {
            const tx = document.getElementById('essay-ans');
            if (tx) tx.oninput = (e) => { state.answers[qid] = e.target.value; scheduleServerSave(); renderNav(); };
        }

        const cbRagu = document.getElementById('cb-ragu');
        cbRagu.checked = Boolean(state.ragu[qid]);
        cbRagu.onchange = (e) => { state.ragu[qid] = e.target.checked; scheduleServerSave(); renderNav(); };

        const btnPrev = document.getElementById('btn-prev');
        const btnNext = document.getElementById('btn-next');
        btnPrev.style.visibility = idx === 0 ? 'hidden' : 'visible';
        btnPrev.onclick = () => showQuestion(idx - 1);
        if (idx === state.questions.length - 1) {
            btnNext.innerHTML = '<i class="fas fa-check"></i>';
            btnNext.style.backgroundColor = 'var(--danger)';
            btnNext.onclick = confirmFinish;
        } else {
            btnNext.innerHTML = '<i class="fas fa-chevron-right"></i>';
            btnNext.style.backgroundColor = '';
            btnNext.onclick = () => showQuestion(idx + 1);
        }
        renderNav();
    }

    function startTimer() {
        const el = document.getElementById('timer-display');
        const render = () => {
            const s = Math.max(0, state.durasiDetik);
            const h = String(Math.floor(s / 3600)).padStart(2, '0');
            const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
            const d = String(s % 60).padStart(2, '0');
            el.innerText = `${h}:${m}:${d}`;
        };
        render();
        state.timerInterval = setInterval(() => {
            if (state.durasiDetik <= 0) {
                clearInterval(state.timerInterval);
                CBT.customAlert('Waktu ujian telah habis! Jawaban akan dikumpulkan otomatis.', 'warning', 'WAKTU HABIS').then(() => finishExam('WAKTU HABIS'));
                return;
            }
            state.durasiDetik--;
            render();
        }, 1000);
    }

    async function confirmFinish() {
        const total = state.questions.length;
        const done = state.questions.filter(isAnswered).length;
        const hasRagu = Object.values(state.ragu).includes(true);
        let msg = `Anda telah menjawab ${done} dari ${total} soal.`;
        if (done < total) msg += `\n\nMasih ada ${total - done} soal yang belum dijawab.`;
        if (hasRagu) msg += `\n\nMasih ada soal yang ditandai RAGU-RAGU.`;
        if (await CBT.customConfirm(`${msg}\n\nYakin ingin mengumpulkan lembar jawaban sekarang?`, 'warning', 'Konfirmasi Selesai', 'Ya, Kumpulkan')) {
            finishExam('NORMAL');
        }
    }

    async function finishExam(status = 'NORMAL') {
        clearInterval(state.timerInterval);
        if (state.violationPollTimer) clearInterval(state.violationPollTimer);
        state.isExamActive = false;
        closeFullscreen();

        if (state.previewMode) {
            document.body.innerHTML = `<div style="display:flex;justify-content:center;align-items:center;min-height:100vh;flex-direction:column;background:var(--bg-main);text-align:center;padding:24px;">
                <div style="font-size:64px;margin-bottom:12px;">🧪</div>
                <h2 style="color:var(--secondary);margin-bottom:8px;">Preview Ujian Selesai</h2>
                <p style="color:var(--text-muted);max-width:480px;">Mode Preview tidak menyimpan nilai, jawaban, atau pelanggaran ke data siswa.</p>
                <button onclick="window.location.href='/dashboard#section-beranda'" class="btn-3d" style="margin-top:20px;">Kembali ke Dashboard</button>
            </div>`;
            return;
        }
        document.body.innerHTML = `<div style="display:flex;justify-content:center;align-items:center;height:100vh;flex-direction:column;background:var(--bg-main);">
            <i class="fas fa-spinner fa-spin fa-4x" style="color:var(--primary);margin-bottom:18px;"></i>
            <h2 style="color:var(--secondary);">Menyimpan Lembar Jawaban...</h2>
        </div>`;
        try {
            await CBT.api('/attempt/submit', {
                method: 'POST',
                body: { attempt_id: state.attemptId, answers: state.answers, ragu: state.ragu, pelanggaran: state.pelanggaran, status },
            });
            try { localStorage.removeItem(localKey()); } catch (_) {}
            document.body.innerHTML = `<div style="display:flex;justify-content:center;align-items:center;height:100vh;flex-direction:column;background:var(--bg-main);text-align:center;padding:20px;">
                <i class="fas fa-check-circle fa-5x" style="color:var(--success);margin-bottom:18px;"></i>
                <h2 style="color:var(--secondary);font-size:2rem;margin-bottom:8px;">Selamat!</h2>
                <p style="color:var(--text-muted);font-size:1.05rem;max-width:480px;">Jawaban Anda telah berhasil direkam dengan aman oleh server lokal sekolah.</p>
                <button onclick="CBT.logout()" class="btn-3d" style="margin-top:24px;padding:12px 26px;"><i class="fas fa-sign-out-alt"></i> Keluar</button>
            </div>`;
        } catch (err) {
            document.body.innerHTML = `<div style="display:flex;justify-content:center;align-items:center;height:100vh;flex-direction:column;background:var(--bg-main);text-align:center;padding:20px;">
                <i class="fas fa-exclamation-triangle fa-5x" style="color:var(--danger);margin-bottom:18px;"></i>
                <h2 style="color:var(--secondary);">Gagal Menyimpan!</h2>
                <p style="color:var(--danger);margin-top:8px;">${esc(err.message)}</p>
                <button onclick="window.location.reload()" class="btn-3d" style="margin-top:22px;background:var(--warning);">Coba Kirim Ulang</button>
            </div>`;
        }
    }

    async function checkTokenVisibility() {
        if (isLinkMode || state.previewMode) {
            document.getElementById('token-wrapper').style.display = 'none';
            return;
        }
        const m = document.getElementById('select-mapel').value;
        const k = document.getElementById('student-class').value;
        if (!m || !k) return;
        try {
            const cfg = await CBT.api(`/attempt/config?mapel=${encodeURIComponent(m)}&kelas=${encodeURIComponent(k)}`);
            document.getElementById('token-wrapper').style.display = cfg.token_required ? 'block' : 'none';
        } catch (_) {}
    }

    async function init() {
        CBT.initTheme(['btn-attempt-dark-mode']);
        CBT.initClock();
        initGlobalSecurity();

        try {
            const meRes = await CBT.api('/me');
            if (!meRes.user) { window.location.replace('/'); return; }
            state.user = meRes.user;
            state.isPrivileged = CBT.isStaff(state.user);
            state.previewMode = wantPreview && state.isPrivileged;

            if (state.isPrivileged) {
                document.body.style.userSelect = 'auto';
                document.body.style.webkitUserSelect = 'auto';
            }
            if (state.previewMode) {
                document.getElementById('portal-badge').innerHTML = '<i class="fas fa-eye"></i> MODE PREVIEW GURU/ADMIN';
                document.getElementById('pre-exam-notice').innerHTML = '<b>Mode Preview Aktif:</b> Jadwal, token, dan kunci pengawas dilewati. Hasil tidak disimpan.';
            }

            document.getElementById('welcome-student').innerText = `Assalamu'alaikum, ${state.user.nama}! 🙏`;
            document.getElementById('input-nama-siswa').value = state.user.nama || '';
            CBT.bindAkunSaya(() => state.user, (u) => { state.user = u; document.getElementById('input-nama-siswa').value = u.nama; });

            const cfg = await CBT.api('/attempt/config');
            const selKelas = document.getElementById('student-class');
            const selMapel = document.getElementById('select-mapel');
            selKelas.innerHTML = '<option value="" disabled selected>-- Pilih Kelas Anda --</option>' + (cfg.list_kelas || []).map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join('');
            selMapel.innerHTML = '<option value="" disabled selected>-- Pilih Mapel Ujian --</option>' + (cfg.list_mapel || []).map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');

            if (urlKelas) { selKelas.value = urlKelas; if (!state.previewMode) selKelas.disabled = true; }
            else if (state.user.class_name) selKelas.value = state.user.class_name;
            if (urlMapel) { selMapel.value = urlMapel; if (!state.previewMode) selMapel.disabled = true; }

            selKelas.addEventListener('change', checkTokenVisibility);
            selMapel.addEventListener('change', checkTokenVisibility);
            checkTokenVisibility();
        } catch (err) {
            window.location.replace('/');
            return;
        }

        const toggleSidebar = () => {
            const sb = document.getElementById('sidebar-nav');
            const ov = document.getElementById('overlay-sidebar');
            sb.classList.toggle('open');
            ov.style.display = sb.classList.contains('open') ? 'block' : 'none';
        };
        document.getElementById('btn-toggle-sidebar').onclick = toggleSidebar;
        document.getElementById('btn-close-sidebar').onclick = toggleSidebar;
        document.getElementById('overlay-sidebar').onclick = toggleSidebar;
        document.getElementById('btn-selesai-ujian').onclick = confirmFinish;
        document.getElementById('btn-batal-kembali').onclick = () => {
            if (state.previewMode) window.location.href = '/dashboard#section-beranda';
            else if (confirm('Yakin ingin membatalkan dan kembali ke halaman Login?')) CBT.logout();
        };

        document.getElementById('btn-verifikasi').onclick = async () => {
            const mapel = document.getElementById('select-mapel').value;
            const kelas = document.getElementById('student-class').value;
            const token = document.getElementById('input-token').value.trim().toUpperCase();
            if (!mapel || !kelas) return CBT.customAlert('Pilih Mapel dan Kelas Anda terlebih dahulu!', 'warning');

            const btn = document.getElementById('btn-verifikasi');
            const orig = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Memverifikasi...';
            try {
                const res = await CBT.api('/attempt/start', {
                    method: 'POST',
                    body: { mapel, kelas, token, link_mode: isLinkMode, preview: state.previewMode },
                });
                state.mapel = mapel;
                state.kelas = kelas;
                state.attemptId = res.attempt_id;
                state.questions = res.questions || [];
                state.answers = res.answers || {};
                state.ragu = res.ragu || {};
                state.pelanggaran = res.pelanggaran || 0;
                state.durasiDetik = res.remaining_detik ?? res.durasi_detik ?? 5400;
                state.isExamActive = true;

                // Merge any unsynced local autosave
                if (!state.previewMode) {
                    try {
                        const saved = JSON.parse(localStorage.getItem(localKey()) || 'null');
                        if (saved?.answers && Object.keys(state.answers).length === 0) state.answers = saved.answers;
                        if (saved?.ragu && Object.keys(state.ragu).length === 0) state.ragu = saved.ragu;
                    } catch (_) {}
                }

                document.getElementById('violation-count').innerText = state.pelanggaran;
                document.getElementById('exam-mapel-title').innerText = `UJIAN: ${mapel.toUpperCase()}`;
                document.getElementById('exam-student-name').innerText = `${state.user.nama} (${state.user.username})`;
                document.getElementById('pre-exam-ui').style.display = 'none';
                document.getElementById('exam-workspace').style.display = 'flex';

                createWatermark(state.user.nama, state.user.username);
                openFullscreen();
                startStrictExamMode();
                showQuestion(0);
                startTimer();
            } catch (err) {
                await CBT.customAlert(err.message, 'error', 'Akses Ditolak');
            } finally {
                btn.disabled = false;
                btn.innerHTML = orig;
            }
        };
    }

    document.addEventListener('DOMContentLoaded', init);
})();
