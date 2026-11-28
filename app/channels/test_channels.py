"""Offline integration tests. No real keys, API charges, model downloads or patient data.

Run: python -m unittest app.channels.test_channels -v
The scripted Claude tool response tests wiring, not live model understanding of 'haan'.
"""
import asyncio
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from starlette.requests import Request
from twilio.request_validator import RequestValidator

from .. import brain, channels, core, inbox
from ..contracts import AgentReply
from ..core import booking, db, store
from . import media, outbound, reminders, state, voice, whatsapp


class ChannelsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {
            'DEMO_MODE': '1', 'REMINDERS_ENABLED': '0', 'ADMIN_PIN': '4321',
            'TWILIO_ACCOUNT_SID': 'AC' + 'a' * 32, 'TWILIO_AUTH_TOKEN': 'test-token',
            'TWILIO_WHATSAPP_FROM': 'whatsapp:+14155238886',
            'PUBLIC_BASE_URL': 'https://demo.example', 'TWILIO_SANDBOX_JOIN_CODE': 'two-words',
        })
        self.env.start(); self.addCleanup(self.env.stop)
        self.patch(db, 'DB_PATH', Path(self.temp.name) / 'test.db')
        self.patch(media, 'MEDIA', Path(self.temp.name) / 'media')
        core.init()
        from ..main import app
        self.client = TestClient(app)
        self.cid = 'wa:+923001234567'
        self.fields = {'From': 'whatsapp:+923001234567', 'MessageSid': 'SM' + '1' * 32,
                       'Body': 'salam', 'NumMedia': '0'}

    def patch(self, obj, name, value):
        p = patch.object(obj, name, value); p.start(); self.addCleanup(p.stop)
        return value

    def post(self, fields=None, signature=True):
        fields = fields or self.fields
        headers = {}
        if signature:
            headers['X-Twilio-Signature'] = RequestValidator('test-token').compute_signature(
                'https://demo.example/webhooks/whatsapp', fields)
        return self.client.post('/webhooks/whatsapp', data=fields, headers=headers)

    def login(self):
        self.assertEqual(self.client.post('/api/admin/login', json={'pin': '4321'}).status_code, 200)

    def appointment(self):
        now = datetime(2030, 1, 7, 11, tzinfo=timezone(timedelta(hours=5)))
        self.patch(booking, 'now_pkt', lambda: now)
        self.patch(reminders, 'now_pkt', lambda: now)
        return booking.book_appointment('فاطمہ', '03001234567', 'checkup', '2030-01-08', '17:00', 'dr-ayesha')['appointment']

    def test_invalid_signature_rejected_and_not_stored(self):
        self.assertEqual(self.post(signature=False).status_code, 403)
        self.assertEqual(store.get_messages(self.cid), [])

    def test_signature_uses_configured_public_url(self):
        self.fields['Body'] = 'اسلام علیکم'
        sender = self.patch(outbound, 'send_whatsapp', MagicMock(return_value=['SMsent']))
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, '<Response></Response>')
        self.assertTrue(response.headers['content-type'].startswith('application/xml'))
        self.assertEqual(sender.call_count, 1)
        with db.connect() as c:
            row = c.execute('SELECT * FROM conversations WHERE conversation_id=?', (self.cid,)).fetchone()
        self.assertEqual(row['user_phone'], '03001234567')
        self.assertEqual(row['channel'], 'whatsapp')

    def test_duplicate_sid_calls_inbox_once(self):
        sender = self.patch(outbound, 'send_whatsapp', MagicMock())
        self.post(); self.post()
        self.assertEqual(len(store.get_messages(self.cid)), 2)
        self.assertEqual(sender.call_count, 1)

    def test_background_work_is_deferred_until_after_ack(self):
        from urllib.parse import urlencode
        body = urlencode(self.fields).encode()
        headers = [(b'content-type', b'application/x-www-form-urlencoded'),
                   (b'x-twilio-signature', RequestValidator('test-token').compute_signature(
                       'https://demo.example/webhooks/whatsapp', self.fields).encode())]
        worker = self.patch(whatsapp, 'process_message', MagicMock())
        async def check():
            async def receive():
                return {'type': 'http.request', 'body': body, 'more_body': False}
            request = Request({'type': 'http', 'method': 'POST', 'path': '/webhooks/whatsapp',
                               'headers': headers, 'query_string': b''}, receive)
            tasks = BackgroundTasks()
            response = await whatsapp.whatsapp_webhook(request, tasks)
            self.assertEqual(response.status_code, 200)
            worker.assert_not_called()
            await tasks()
            worker.assert_called_once()
        asyncio.run(check())

    def test_staff_takeover_reply_and_release(self):
        sender = self.patch(outbound, 'send_whatsapp', MagicMock())
        store.ensure_conversation(self.cid, 'whatsapp', '03001234567')
        store.set_human_active(self.cid, True)
        self.post(); sender.assert_not_called()
        self.assertTrue(inbox.staff_reply(self.cid, 'Staff reply'))
        sender.assert_called_once_with(self.cid, 'Staff reply')
        store.set_human_active(self.cid, False)
        self.fields['MessageSid'] = 'SM' + '2' * 32
        self.post(); self.assertEqual(sender.call_count, 2)

    def test_text_splitting_and_separate_audio_message(self):
        fake = MagicMock(); fake.messages.create.return_value.sid = 'SMsent'
        self.patch(outbound, 'Client', MagicMock(return_value=fake))
        result = outbound.send_whatsapp('03001234567', 'ا' * 3100, 'https://demo.example/audio.mp3')
        calls = fake.messages.create.call_args_list
        self.assertEqual([len(c.kwargs['body']) for c in calls[:3]], [1500, 1500, 100])
        self.assertEqual(calls[0].kwargs['to'], 'whatsapp:+923001234567')
        self.assertEqual(calls[3].kwargs['media_url'], ['https://demo.example/audio.mp3'])
        self.assertNotIn('body', calls[3].kwargs)
        self.assertEqual(len(result), 4)

    def test_send_outbound_returns_false_on_transport_error(self):
        self.patch(outbound, 'send_whatsapp', MagicMock(side_effect=RuntimeError('network')))
        self.assertFalse(channels.send_outbound(self.cid, 'hello'))

    def test_voice_in_and_spoken_reply(self):
        self.fields.update(NumMedia='1', MediaContentType0='audio/ogg', MediaUrl0='https://api.twilio.com/audio')
        self.patch(media, 'download_audio', MagicMock(return_value=b'audio'))
        self.patch(voice, 'transcribe', MagicMock(return_value='کل وقت چاہیے'))
        self.patch(voice, 'synthesize', MagicMock(return_value=b'mp3'))
        receive = self.patch(inbox, 'receive', MagicMock(return_value=AgentReply(text='جی ضرور')))
        send = self.patch(outbound, 'send_whatsapp', MagicMock())
        self.assertEqual(self.post().status_code, 200)
        msg = receive.call_args.args[0]
        self.assertTrue(msg.is_voice)
        self.assertEqual(msg.text, 'کل وقت چاہیے')
        self.assertTrue(msg.audio_url.endswith('.ogg'))
        self.assertEqual(send.call_count, 2)
        self.assertTrue(send.call_args.kwargs['media_url'].startswith('https://demo.example/static/media/'))

    def test_silent_and_failed_voice_get_fallback(self):
        self.fields.update(NumMedia='1', MediaContentType0='audio/ogg', MediaUrl0='https://api.twilio.com/audio')
        self.patch(media, 'download_audio', MagicMock(return_value=b'audio'))
        transcriber = self.patch(voice, 'transcribe', MagicMock(return_value=''))
        receive = self.patch(inbox, 'receive', MagicMock())
        send = self.patch(outbound, 'send_whatsapp', MagicMock())
        self.post(); receive.assert_not_called()
        send.assert_called_with(self.cid, whatsapp.VOICE_FALLBACK)
        self.fields['MessageSid'] = 'SM' + '3' * 32
        transcriber.side_effect = RuntimeError('bad audio')
        self.post(); self.assertEqual(send.call_count, 2)

    def test_transcription_forces_urdu_and_filters_noise(self):
        model = MagicMock()
        model.transcribe.return_value = (iter([
            SimpleNamespace(text=' اردو ', no_speech_prob=0.1, avg_logprob=-0.2),
            SimpleNamespace(text='noise', no_speech_prob=0.9, avg_logprob=-0.2),
        ]), SimpleNamespace(duration=5))
        self.patch(voice, 'load_model', lambda: model)
        self.assertEqual(voice.transcribe(b'audio'), 'اردو')
        self.assertEqual(model.transcribe.call_args.kwargs['language'], 'ur')
        self.assertTrue(model.transcribe.call_args.kwargs['vad_filter'])

    def test_media_download_does_not_leak_credentials_to_other_hosts(self):
        for url in ['http://api.twilio.com/x', 'https://evil.example/x',
                    'https://api.twilio.com.evil.example/x', 'https://u:p@api.twilio.com/x']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                media.download_audio(url)

    def test_media_cleanup_expires_audio(self):
        url = media.save_audio(b'audio', 'audio/ogg', self.cid)
        path = media.MEDIA / url.rsplit('/', 1)[-1]
        os.utime(path, (0, 0))
        media.cleanup()
        self.assertFalse(path.exists())

    def test_staff_only_reminder_endpoint(self):
        self.assertEqual(self.client.post('/api/admin/reminders/send').status_code, 401)
        self.login()
        self.patch(outbound, 'send_whatsapp', MagicMock())
        self.assertEqual(self.client.post('/api/admin/reminders/send').json()['sent'], [])

    def test_reminders_once_and_real_brain_history(self):
        appt = self.appointment()
        send = self.patch(outbound, 'send_whatsapp', MagicMock())
        result = reminders.send_due_reminders()
        self.assertEqual(result['sent'], [appt['ref']])
        self.assertEqual(reminders.send_due_reminders()['sent'], [])
        self.assertEqual(send.call_count, 1)
        from ..brain.agent import _load
        self.assertIn(appt['ref'], _load(self.cid)[-1]['content'][0]['text'])
        self.assertEqual(store.get_messages(self.cid)[-1]['intent'], 'reminder')
        self.assertTrue(booking.find_appointments('03001234567')['upcoming'][0]['reminder_sent_at'])

    def test_reminder_then_haan_dispatches_real_confirm_tool_and_dashboard(self):
        appt = self.appointment()
        self.patch(outbound, 'send_whatsapp', MagicMock())
        reminders.send_due_reminders()
        from ..brain import agent
        def response(content, stop):
            return SimpleNamespace(content=[SimpleNamespace(model_dump=lambda **kwargs: b) for b in content], stop_reason=stop)
        # Script the external model's decision, execute real inbox, brain loop, tool, DB and dashboard.
        calls = [response([{'type': 'tool_use', 'id': 'confirm-1', 'name': 'confirm_appointment',
                            'input': {'ref': appt['ref'], 'phone': '03001234567'}}], 'tool_use'),
                 response([{'type': 'text', 'text': 'آپ کی حاضری کی تصدیق ہو گئی ہے۔'}], 'end_turn')]
        create = self.patch(agent, '_create', MagicMock(side_effect=calls))
        self.patch(brain, 'claude_available', lambda: True)
        # handle_message resolves claude_available in agent's module, so patch that binding too.
        self.patch(agent, 'claude_available', lambda: True)
        self.fields['Body'] = 'haan'
        self.post()
        self.assertEqual(create.call_count, 2)
        self.login()
        summary = self.client.get('/api/admin/summary').json()
        self.assertTrue(next(a for a in summary['appointments'] if a['ref'] == appt['ref'])['confirmed'])
        self.assertTrue(any(e['type'] == 'confirmed' for m in store.get_messages(self.cid) for e in m['events']))

    def test_uncertain_reminder_failure_is_not_sent_twice(self):
        self.appointment()
        send = self.patch(outbound, 'send_whatsapp', MagicMock(side_effect=TimeoutError()))
        self.assertEqual(len(reminders.send_due_reminders()['failed']), 1)
        self.assertEqual(len(reminders.send_due_reminders()['skipped']), 1)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(store.get_messages(self.cid), [])

    def test_no_credentials_does_not_claim_reminders(self):
        self.appointment()
        os.environ['TWILIO_AUTH_TOKEN'] = ''
        with self.assertRaises(RuntimeError): reminders.send_due_reminders()
        with db.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM channel_reminders').fetchone()[0], 0)

    def test_reminder_claim_is_atomic(self):
        from concurrent.futures import ThreadPoolExecutor
        appt = self.appointment()
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(lambda _: state.claim_reminder(appt), range(12))), 1)

    def test_reminder_window(self):
        for hour in (0, 9, 20, 23): self.assertFalse(reminders.in_sending_window(datetime(2030, 1, 7, hour)))
        for hour in (10, 15, 19): self.assertTrue(reminders.in_sending_window(datetime(2030, 1, 7, hour)))

    def test_web_voice_flag_and_staff_poll(self):
        receive = self.patch(inbox, 'receive', MagicMock(return_value=AgentReply(text='جی')))
        result = self.client.post('/api/chat', json={'message': 'السلام علیکم', 'is_voice': True})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(receive.call_args.args[0].is_voice)
        cid = result.json()['session_id']
        store.ensure_conversation(cid, 'web')
        inbox.staff_reply(cid, 'Hello')
        self.assertEqual(self.client.get(f'/api/chat/{cid}/messages').json()['messages'][0]['text'], 'Hello')

    def test_router_lifespan_runs_and_stops_scheduler(self):
        tick = self.patch(media, 'cleanup', MagicMock())
        with self.client as client:
            self.assertEqual(client.get('/api/health').status_code, 200)
            self.assertIsNotNone(client.get('/admin/channels'))
        self.assertGreaterEqual(tick.call_count, 1)

    def test_join_qr_and_widget_are_available(self):
        self.login()
        response = self.client.get('/api/admin/channels/join-qr')
        self.assertEqual(response.status_code, 200)
        self.assertIn('<svg', response.text)
        self.assertEqual(self.client.get('/static/widget/raabta.js').status_code, 200)


if __name__ == '__main__':
    unittest.main()
