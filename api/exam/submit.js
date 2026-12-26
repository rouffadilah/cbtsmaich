const admin = require('firebase-admin');

function getApp() {
  if (admin.apps.length) return admin.app();
  const raw = process.env.FIREBASE_SERVICE_ACCOUNT_JSON || process.env.FIREBASE_SERVICE_ACCOUNT;
  if (!raw) throw new Error('FIREBASE_SERVICE_ACCOUNT belum dikonfigurasi.');
  const serviceAccount = typeof raw === 'string' ? JSON.parse(raw) : raw;
  return admin.initializeApp({ credential: admin.credential.cert(serviceAccount), projectId: process.env.FIREBASE_PROJECT_ID || serviceAccount.project_id });
}
function send(res, status, data) { res.status(status).setHeader('Content-Type', 'application/json; charset=utf-8'); res.setHeader('Cache-Control', 'no-store'); return res.end(JSON.stringify(data)); }
function rolesOf(profile) { const value = profile.role ?? profile.roles ?? []; return (Array.isArray(value) ? value : [value]).map(v => String(v).trim().toLowerCase()); }
function asArray(value) { return Array.isArray(value) ? value : value == null ? [] : [value]; }
function shuffle(items) { const result = [...items]; for (let i = result.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [result[i], result[j]] = [result[j], result[i]]; } return result; }
function publicQuestion(id, data) { const safe = { id, ...data }; ['kunci_jawaban','jawaban_benar','answer','answers','correctAnswer','correctAnswers','kunciJawaban','jawabanBenar','answerKey','correct_answer','kunci','pembahasan'].forEach(key => delete safe[key]); return safe; }
function scoreObjective(questions, answers) {
  let totalWeight = 0, earnedWeight = 0; const essayAnswers = {};
  for (const q of questions) {
    const type = String(q.tipe || q.tipe_soal || 'PG').toUpperCase(); const answer = answers[q.id];
    if (['PG','PGK','MENJODOHKAN'].includes(type)) {
      const n = Number(q.bobot); const weight = Number.isFinite(n) && n > 0 ? n : 1; totalWeight += weight;
      if (type === 'PG') { const key = q.kunci_jawaban ?? q.jawaban_benar; if (typeof key === 'string' && answer === key) earnedWeight += weight; }
      else if (type === 'PGK') { const key = Array.isArray(q.kunci_jawaban) ? q.kunci_jawaban : []; const submitted = Array.isArray(answer) ? [...new Set(answer)] : []; if (key.length && submitted.length === key.length && key.every(v => submitted.includes(v))) earnedWeight += weight; }
      else { const pairs = Array.isArray(q.pasangan) ? q.pasangan : []; const submitted = answer && typeof answer === 'object' && !Array.isArray(answer) ? answer : {}; if (pairs.length) { const correct = pairs.filter(p => p && Object.prototype.hasOwnProperty.call(submitted, String(p.kiri)) && submitted[String(p.kiri)] === p.kanan).length; earnedWeight += (correct / pairs.length) * weight; } }
    } else essayAnswers[q.id] = typeof answer === 'string' ? answer.slice(0, 12000) : '';
  }
  return { skorPG: totalWeight ? Math.round((earnedWeight / totalWeight) * 100) : 0, totalBobotPG: totalWeight, jawabanEsai: essayAnswers, statusEsai: Object.keys(essayAnswers).length ? 'menunggu_penilaian' : 'tidak_ada' };
}
module.exports = async (req, res) => {
  if (req.method !== 'POST') { res.setHeader('Allow', 'POST'); return send(res, 405, { error: 'Metode tidak diizinkan.' }); }
  try {
    const app = getApp(), auth = app.auth(), db = app.firestore();
    const authorization = req.headers.authorization || '';
    if (!authorization.startsWith('Bearer ')) return send(res, 401, { error: 'Token autentikasi tidak ditemukan.' });
    const decoded = await auth.verifyIdToken(authorization.slice(7), true);
    const profileSnap = await db.collection('users').doc(decoded.uid).get();
    if (!profileSnap.exists) return send(res, 403, { error: 'Profil pengguna tidak ditemukan.' });
    const profile = profileSnap.data(), roles = rolesOf(profile);
    if (!roles.includes('siswa') || roles.some(r => ['admin','guru'].includes(r))) return send(res, 403, { error: 'Endpoint ini hanya untuk akun siswa.' });
    const body = typeof req.body === 'string' ? JSON.parse(req.body) : (req.body || {});
    const action = String(body.action || ''), subject = String(body.mataPelajaran || '').trim(), studentClass = String(body.kelas || '').trim();
    if (!subject || !studentClass || subject.length > 160 || studentClass.length > 100) return send(res, 400, { error: 'Mata pelajaran dan kelas wajib diisi.' });
    if (!asArray(profile.kelas).map(String).includes(studentClass)) return send(res, 403, { error: 'Kelas tidak sesuai dengan profil siswa.' });
    const settings = db.collection('pengaturan'), scheduleKey = subject + '_' + studentClass;
    const [scheduleSnap, durationSnap, tokenSnap] = await Promise.all([settings.doc('jadwal_ujian').get(), settings.doc('waktu_ujian').get(), settings.doc('token_ujian').get()]);
    const durationMinutes = Number.parseInt(durationSnap.exists ? durationSnap.data()[scheduleKey] : null, 10) || 90;
    if (durationMinutes < 1 || durationMinutes > 360) return send(res, 400, { error: 'Durasi ujian tidak valid.' });
    const scheduled = scheduleSnap.exists ? scheduleSnap.data()[scheduleKey] : null;
    const tokenKey = 'token_' + subject + '_' + studentClass, tokenData = tokenSnap.exists ? tokenSnap.data()[tokenKey] : null;
    const requiredToken = tokenData && typeof tokenData === 'object' ? tokenData.code : tokenData;
    if (action === 'resume') {
      const attemptId = String(body.attemptId || '').trim();
      if (!/^[A-Za-z0-9_-]{10,100}$/.test(attemptId)) return send(res, 400, { error: 'ID sesi untuk dilanjutkan tidak valid.' });
      const attemptRef = db.collection('exam_attempts').doc(attemptId), attemptSnap = await attemptRef.get();
      if (!attemptSnap.exists) return send(res, 404, { error: 'Sesi ujian tersimpan tidak ditemukan. Hubungi pengawas.' });
      const attempt = attemptSnap.data();
      if (attempt.uid !== decoded.uid || attempt.mataPelajaran !== subject || attempt.kelas !== studentClass) return send(res, 403, { error: 'Sesi tersimpan bukan milik akun, kelas, atau mata pelajaran ini.' });
      if (attempt.status !== 'in_progress') return send(res, 409, { error: 'Sesi ujian ini sudah dikumpulkan atau tidak aktif.' });
      if (!attempt.expiresAt || attempt.expiresAt.toMillis() <= Date.now()) return send(res, 403, { error: 'Waktu sesi ujian telah berakhir. Hubungi pengawas.' });
      const ids = Array.isArray(attempt.questionIds) ? attempt.questionIds : [];
      if (!ids.length || ids.length > 300) return send(res, 409, { error: 'Daftar soal sesi tidak valid. Hubungi pengawas.' });
      const docs = await db.getAll(...ids.map(id => db.collection('bank_soal').doc(id)));
      if (docs.some(doc => !doc.exists)) return send(res, 409, { error: 'Soal sesi tidak tersedia lagi. Hubungi pengawas.' });
      return send(res, 200, { attemptId, expiresAt: attempt.expiresAt.toDate().toISOString(), questions: docs.map((doc,i) => publicQuestion(ids[i], doc.data())), resumed: true });
    }
    if (action === 'start') {
      if (scheduled) { const start = new Date(scheduled).getTime(); if (!Number.isFinite(start)) return send(res, 400, { error: 'Jadwal ujian tidak valid.' }); if (Date.now() < start) return send(res, 403, { error: 'Ujian belum dimulai.' }); if (Date.now() > start + durationMinutes * 60000) return send(res, 403, { error: 'Waktu ujian telah berakhir.' }); }
      if (requiredToken && String(requiredToken).trim() && String(body.token || '').trim().toUpperCase() !== String(requiredToken).trim().toUpperCase()) return send(res, 403, { error: 'Token ujian tidak sesuai.' });
    }
    if (action === 'start') {
      const snap = await db.collection('bank_soal').where('mataPelajaran', '==', subject).get(), questions = [];
      snap.forEach(doc => { const data = doc.data(), classes = asArray(data.kelas).map(String); if (classes.includes(studentClass) || classes.includes('Umum') || classes.length === 0) questions.push({ id: doc.id, data }); });
      if (!questions.length) return send(res, 404, { error: 'Soal belum tersedia untuk kelas dan mata pelajaran ini.' });
      const randomSnap = await settings.doc('acak_soal').get(), shouldShuffle = randomSnap.exists && Boolean(randomSnap.data()[scheduleKey]);
      const selected = shouldShuffle ? shuffle(questions) : questions, attemptRef = db.collection('exam_attempts').doc(), expiresAt = Date.now() + durationMinutes * 60000;
      await attemptRef.create({ uid: decoded.uid, nama: String(profile.nama || '').slice(0,160), username: String(profile.username || decoded.email || '').slice(0,160), kelas: studentClass, mataPelajaran: subject, questionIds: selected.map(x => x.id), startedAt: admin.firestore.FieldValue.serverTimestamp(), expiresAt: admin.firestore.Timestamp.fromMillis(expiresAt), status: 'in_progress', version: 1 });
      return send(res, 200, { attemptId: attemptRef.id, expiresAt: new Date(expiresAt).toISOString(), questions: selected.map(x => publicQuestion(x.id, x.data)) });
    }
    if (action === 'submit') {
      const attemptId = String(body.attemptId || '').trim(), answers = body.jawaban;
      if (!/^[A-Za-z0-9_-]{10,100}$/.test(attemptId) || !answers || typeof answers !== 'object' || Array.isArray(answers)) return send(res, 400, { error: 'Data pengumpulan ujian tidak valid.' });
      const attemptRef = db.collection('exam_attempts').doc(attemptId), attemptSnap = await attemptRef.get();
      if (!attemptSnap.exists) return send(res, 404, { error: 'Sesi ujian tidak ditemukan.' });
      const attempt = attemptSnap.data();
      if (attempt.uid !== decoded.uid || attempt.mataPelajaran !== subject || attempt.kelas !== studentClass) return send(res, 403, { error: 'Sesi ujian tidak sesuai dengan akun ini.' });
      if (attempt.status !== 'in_progress') return send(res, 409, { error: 'Ujian ini sudah dikumpulkan.' });
      if (!attempt.expiresAt || attempt.expiresAt.toMillis() + 30000 < Date.now()) return send(res, 403, { error: 'Waktu ujian telah habis. Hubungi pengawas.' });
      const ids = Array.isArray(attempt.questionIds) ? attempt.questionIds : [];
      if (!ids.length || ids.length > 300 || Object.keys(answers).some(id => !ids.includes(id))) return send(res, 400, { error: 'Daftar soal atau jawaban tidak valid.' });
      const docs = await db.getAll(...ids.map(id => db.collection('bank_soal').doc(id)));
      if (docs.some(doc => !doc.exists)) return send(res, 409, { error: 'Soal pada sesi sudah berubah atau tidak tersedia.' });
      const questions = docs.map((doc, i) => ({ id: ids[i], ...doc.data() })), scoring = scoreObjective(questions, answers);
      const resultRef = db.collection('hasil_ujian').doc(), status = ['NORMAL','DISKUALIFIKASI'].includes(String(body.statusPelanggaran)) ? String(body.statusPelanggaran) : 'NORMAL';
      const result = { uid: decoded.uid, nama: String(profile.nama || '').slice(0,160), username: String(profile.username || decoded.email || '').slice(0,160), kelas: studentClass, mataPelajaran: subject, jawaban: answers, jawabanEsai: scoring.jawabanEsai, skorPG: scoring.skorPG, skor: scoring.skorPG, totalBobotPG: scoring.totalBobotPG, statusEsai: scoring.statusEsai, nilaiEsai: null, pelanggaran: Math.max(0,Math.min(20,Number.parseInt(body.pelanggaran,10)||0)), statusPelanggaran: status, waktuSubmit: new Date().toISOString(), statusPenilaian: scoring.statusEsai === 'menunggu_penilaian' ? 'menunggu_penilaian_esai' : 'selesai', source: 'server_scored_v1' };
      await db.runTransaction(async tx => { const latest = await tx.get(attemptRef); if (!latest.exists || latest.data().uid !== decoded.uid || latest.data().status !== 'in_progress') throw new Error('ATTEMPT_ALREADY_SUBMITTED'); tx.create(resultRef, result); tx.update(attemptRef, { status: 'submitted', submittedAt: admin.firestore.FieldValue.serverTimestamp(), resultId: resultRef.id }); });
      return send(res, 200, { success: true, resultId: resultRef.id, skorPG: scoring.skorPG, statusPenilaian: result.statusPenilaian, message: scoring.statusEsai === 'menunggu_penilaian' ? 'Jawaban tersimpan. Nilai esai menunggu pemeriksaan guru.' : 'Ujian berhasil dikumpulkan.' });
    }
    return send(res, 400, { error: 'Aksi tidak dikenal.' });
  } catch (error) { if (error.message === 'ATTEMPT_ALREADY_SUBMITTED') return send(res, 409, { error: 'Ujian ini sudah dikumpulkan.' }); console.error('EXAM_API_ERROR', error); return send(res, 500, { error: 'Terjadi kesalahan saat memproses ujian.' }); }
}