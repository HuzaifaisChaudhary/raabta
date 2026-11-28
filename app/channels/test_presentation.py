"""Scripted demo integration: real inbox and dashboard storage, no Claude calls."""
import unittest
from unittest.mock import patch
from .test_channels import ChannelsTest
from .. import brain, inbox
from ..contracts import IncomingMessage
from ..core import store

class PresentationTest(ChannelsTest):
    def test_scripted_booking_reminder_confirmation_cancel(self):
        with patch.dict('os.environ', {'DEMO_MODE':'1','PRESENTATION_MODE':'1'}), patch('app.brain.agent._create', side_effect=AssertionError('Claude must not run')):
            def send(text):
                return inbox.receive(IncomingMessage(channel='web', conversation_id='web:presentation-check', text=text))
            self.assertIn('پندرہ سو', send('فیس کتنی ہے؟').text)
            booked=send('نمونہ اپائنٹمنٹ بک کریں')
            self.assertEqual(booked.events[0].type,'booked')
            ref=booked.events[0].data['appointment']['ref']
            self.assertEqual(send('یاد دہانی دکھائیں').events[0].type,'reminder_sent')
            self.assertEqual(send('جی').events[0].type,'confirmed')
            self.login()
            appointments=self.client.get('/api/admin/summary').json()['appointments']
            self.assertTrue(next(a for a in appointments if a['ref']==ref)['confirmed'])
            self.assertEqual(send('بکنگ منسوخ کریں').events[0].type,'cancelled')
            self.assertEqual(send('عملے سے بات کرنی ہے').events[0].type,'handoff')
            store.set_human_active('web:presentation-check',True)
            self.assertIsNone(send('hello'))
            store.set_human_active('web:presentation-check',False)
            self.assertIsNotNone(send('السلام علیکم'))

if __name__=='__main__': unittest.main()
