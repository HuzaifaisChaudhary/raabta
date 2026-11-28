"""Scripted presentation scenarios. No model calls; bookings still use the real core."""
import hashlib
from datetime import timedelta

from ..contracts import AgentReply, Event
from ..core import booking, now_pkt


def handle(msg):
    text = msg.text.lower().strip()
    # A stable fictional mobile number for each demo conversation keeps sessions separate.
    phone = '030' + str(int(hashlib.sha256(msg.conversation_id.encode()).hexdigest()[:12], 16) % 100000000).zfill(8)
    def reply(value, kind='faq', event=None):
        return AgentReply(text=value, language='ur', handled_by='demo', intent=kind,
                          events=[Event(type=event['type'], conversation_id=msg.conversation_id,
                                        data={k:v for k,v in event.items() if k != 'type'})] if event else [])
    upcoming = booking.find_appointments(phone)['upcoming']
    appt = upcoming[0] if upcoming else None
    if any(word in text for word in ('شدید', 'سوج', 'bleed', 'emergency', 'sooj')):
        result = booking.escalate_to_human('Presentation: patient reports severe pain', 'emergency', phone,
                                          msg.text, _session_id=msg.conversation_id)
        return reply('شدید سوجن، خون یا سانس میں دشواری ہو تو فوراً ہسپتال کی ایمرجنسی جائیں یا 1122 پر کال کریں۔ کلینک کے عملے کو بھی اطلاع دے دی گئی ہے۔', 'emergency', result['event'])
    if any(word in text for word in ('عمل', 'انسان', 'staff', 'human')):
        result = booking.escalate_to_human('Presentation: patient requested reception', patient_phone=phone,
                                          _session_id=msg.conversation_id)
        return reply('جی، آپ کی درخواست استقبالیہ کو بھیج دی گئی ہے۔ عملہ ڈیش بورڈ سے گفتگو سنبھال سکتا ہے۔', 'handoff', result['event'])
    if any(word in text for word in ('فیس', 'price', 'fee')):
        return reply('معائنے کی فیس پندرہ سو روپے ہے۔ دانتوں کی صفائی چار سے چھ ہزار روپے اور فلنگ پینتیس سو سے چھ ہزار روپے فی دانت ہے۔ حتمی فیس معائنے کے بعد بتائی جائے گی۔')
    if any(word in text for word in ('کھل', 'اوقات', 'hours', 'timing')):
        return reply('کلینک پیر سے ہفتہ صبح دس سے دوپہر دو اور شام پانچ سے رات نو بجے تک کھلا ہے۔ جمعہ کو صبح کا وقت ساڑھے بارہ تک ہے۔ اتوار کو چھٹی ہے۔')
    if any(word in text for word in ('پتہ', 'کہاں', 'address', 'location')):
        return reply('ہمارا کلینک پلاٹ اکیس، مین بلیوارڈ، گلبرگ تھری، لاہور میں لبرٹی چوک کے قریب ہے۔ سامنے مفت پارکنگ موجود ہے۔')
    if any(word in text for word in ('ڈاکٹر', 'doctor')) and not any(w in text for w in ('بک', 'book', 'وقت')):
        return reply('ڈاکٹر عائشہ خان عام معائنہ، بچوں کے دانتوں اور بریسز کی ماہر ہیں۔ ڈاکٹر بلال احمد روٹ کینال، امپلانٹ اور دانت نکالنے کا علاج کرتے ہیں۔')
    if any(word in text for word in ('منسوخ', 'cancel')):
        if not appt: return reply('پہلے نمونہ اپائنٹمنٹ بک کرنے والا بٹن دبائیں۔')
        result = booking.cancel_appointment(appt['ref'], phone)
        return reply('آپ کی نمونہ اپائنٹمنٹ منسوخ کر دی گئی ہے۔ آپ دوبارہ نئی بکنگ کر سکتے ہیں۔', 'cancel', result['event'])
    if text in ('جی', 'ہاں', 'haan', 'han', 'yes', 'ji'):
        if not appt: return reply('پہلے نمونہ اپائنٹمنٹ بک کریں، پھر اپنی حاضری کی تصدیق کریں۔')
        result = booking.confirm_appointment(appt['ref'], phone)
        return reply('شکریہ فاطمہ! آپ کی حاضری کی تصدیق ہو گئی ہے۔ مقررہ وقت سے دس منٹ پہلے تشریف لائیں۔', 'confirm', result['event'])
    if any(word in text for word in ('یاد', 'remind')):
        if not appt: return reply('یاد دہانی دیکھنے کے لیے پہلے نمونہ اپائنٹمنٹ بک کریں۔')
        return reply(f"السلام علیکم فاطمہ! آپ کی اپائنٹمنٹ {appt['date']} کو {appt['time_12h']} پر ڈاکٹر عائشہ کے ساتھ ہے۔ تصدیق کے لیے جی لکھیں۔ یہ یاد دہانی اسی ویب چیٹ میں دکھائی گئی ہے۔", 'reminder',
                     {'type':'reminder_sent', 'appointment':appt})
    if any(word in text for word in ('میری بکنگ', 'my booking')):
        if not appt: return reply('ابھی آپ کی کوئی نمونہ بکنگ نہیں ہے۔ بکنگ والا بٹن دبائیں۔')
        return reply(f"فاطمہ، آپ کی بکنگ {appt['date']} کو {appt['time_12h']} پر ہے۔ حوالہ {appt['ref']} ہے۔", 'lookup')
    if any(word in text for word in ('بک', 'book', 'وقت', 'time', 'appointment')):
        if appt: return reply(f"آپ کی نمونہ بکنگ پہلے سے موجود ہے: {appt['date']}، {appt['time_12h']}۔ یاد دہانی یا تصدیق والا بٹن آزمائیں۔")
        for offset in range(1, 15):
            day = now_pkt().replace(tzinfo=None) + timedelta(days=offset)
            slots = booking.free_slots('dr-ayesha', day)
            if slots:
                result = booking.book_appointment('فاطمہ — Demo', phone, 'checkup', day.strftime('%Y-%m-%d'), slots[0], 'dr-ayesha', notes='Scripted presentation booking; fictional patient')
                a = result['appointment']
                return reply(f"فاطمہ، آپ کا نمونہ معائنہ {a['date']} کو {a['time_12h']} پر ڈاکٹر عائشہ کے ساتھ بک ہو گیا ہے۔ بکنگ ڈیش بورڈ پر بھی نظر آئے گی۔", 'booking', result['event'])
        return reply('فی الحال کوئی وقت خالی نہیں۔ استقبالیہ سے رابطہ کریں۔')
    return reply('السلام علیکم! میں رابطہ، آپ کی کلینک اسسٹنٹ ہوں۔ اس نمونہ پیشکش میں فیس، اوقات، ڈاکٹرز، بکنگ اور یاد دہانی کے بٹن آزمائیں۔ آپ اردو، رومن اردو یا انگریزی میں بھی سوال لکھ سکتے ہیں۔')
