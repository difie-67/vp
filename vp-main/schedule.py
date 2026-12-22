"""When may a channel publish somebody else's post? Pure date maths, no I/O."""
from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo

ALL_DAYS=(0,1,2,3,4,5,6)

def policy_of(ch):
    return {'mode':ch['accept_mode'],'days':tuple(ch['window_days']),'from':ch['window_from'],'to':ch['window_to'],'tz':ch['tz']}

def next_allowed(policy,t):
    """Earliest moment >= t inside the channel's allowed window (days + hours in its own time zone)."""
    if policy['mode']!='window':
        return t
    zone=ZoneInfo(policy['tz'])
    local=t.astimezone(zone)
    for d in range(9):
        day=local.date()+timedelta(days=d)
        if day.weekday() not in policy['days']:
            continue
        start=datetime.combine(day,policy['from'],tzinfo=zone)
        end=datetime.combine(day,policy['to'],tzinfo=zone)
        if t<end:
            return max(t,start)
    return t

def when_text(t,tz):
    """'сегодня в 20:00' / 'завтра в 12:00' / 'в чт, 24.12 в 17:00' in the reader's time zone."""
    zone=ZoneInfo(tz)
    l=t.astimezone(zone)
    today=datetime.now(zone).date()
    if l.date()==today: day='сегодня'
    elif l.date()==today+timedelta(days=1): day='завтра'
    else: day=('пн','вт','ср','чт','пт','сб','вс')[l.weekday()]+f", {l:%d.%m}"
    return f"{day} в {l:%H:%M}"
