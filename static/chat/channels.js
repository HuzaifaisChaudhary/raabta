const $ = (selector) => document.querySelector(selector);
async function refresh() {
  $('#send').disabled = true;
  try {
    const response = await fetch('/api/admin/channels/status');
    if (!response.ok) throw new Error(response.status === 401 ? 'Sign in at /admin, then reopen this page.' : 'Cannot reach channel controls.');
    const data = await response.json();
    $('#status').textContent = `Twilio: ${data.twilio_configured ? 'configured' : 'missing credentials'}\nPublic HTTPS URL: ${data.public_url_configured ? 'configured' : 'missing'}\nStaff PIN: ${data.staff_pin_configured ? 'configured' : 'required'}\nLocal Urdu model: ${data.model} (${data.whisper_loaded ? 'loaded' : 'loads on first voice note'})\nAutomatic reminders: ${data.reminders_enabled ? 'enabled' : 'disabled'}`;
    $('#send').disabled = !data.twilio_configured || !data.staff_pin_configured;
    $('#due').replaceChildren();
    for (const a of data.due) {
      const li = document.createElement('li');
      li.textContent = `${a.ref} · ${a.patient_name} · ${a.date} ${a.time_12h}`;
      $('#due').append(li);
    }
    $('#media').replaceChildren();
    for (const item of data.media) {
      const li = document.createElement('li');
      const label = document.createElement('p'); label.textContent = `${item.conversation_id} · ${item.created_at} UTC`;
      const audio = document.createElement('audio'); audio.controls = true; audio.preload = 'none';
      audio.src = '/static/media/' + encodeURIComponent(item.filename);
      li.append(label, audio); $('#media').append(li);
    }
  } catch (err) { $('#status').textContent = err.message; }
}
$('#refresh').onclick = refresh;
$('#send').onclick = async () => {
  $('#send').disabled = true;
  $('#result').textContent = 'Sending…';
  try {
    const response = await fetch('/api/admin/reminders/send', {method:'POST'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || 'Could not send reminders.');
    $('#result').textContent = `Accepted: ${data.sent.length}. Failed / needs review: ${data.failed.length}. Previously claimed: ${data.skipped.length}.`;
  } catch (err) { $('#result').textContent = err.message; }
  await refresh();
};
$('#print').onclick = () => window.print();
fetch('/api/admin/channels/join-qr').then(async (response) => {
  if (!response.ok) throw new Error('Set TWILIO_SANDBOX_JOIN_CODE in .env and sign in at /admin to display the join QR.');
  $('#qr').src = URL.createObjectURL(await response.blob()); $('#qr').hidden = false;
}).catch(err => { $('#qrError').textContent = err.message; });
refresh();
