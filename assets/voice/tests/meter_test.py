"""Local meter and recorder panel checks. No audio devices, app-server or network."""
from array import array
import math
from pathlib import Path
import re
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import voice


def tone(db):
    amplitude=32767*10**(db/20)
    return array('h',(round(amplitude*math.sin(2*math.pi*200*i/voice.RATE))
                      for i in range(voice.RATE//10)))


def check_meter():
    assert voice.signal_db(b'')==voice.signal_db(bytes(3200))==voice.METER_FLOOR
    assert voice.meter_count(voice.METER_FLOOR,44)==0
    assert voice.meter_count(voice.signal_db(array('h',[-32768]*1600).tobytes()),44)==44
    counts=[]
    transient=[]
    for peak in (-45,-36,-30,-24,-18,-12,-6,0):
        values=tone(peak)
        pcm=bytearray(values.tobytes())
        db=voice.signal_db(pcm)
        assert pcm==values.tobytes()
        assert abs(db-(peak-3.0103))<.02, (peak,db)
        counts.append(voice.meter_count(db,44))
        values[0]=32767  # Same loudest sample for every test
        transient.append(voice.meter_count(voice.signal_db(values.tobytes()),44))
    assert counts==sorted(set(counts)) and counts[0]<7 and counts[-1]>=40
    assert len(set(transient))>=6 and transient[-1]-transient[0]>18
    assert voice.signal_db(tone(0).tobytes()+bytes(3200))==voice.METER_FLOOR
    print('Sine levels (of 44):',counts,'With a fixed peak:',transient)


def check_menu():
    chat=dict(id='abcdef0123',name='Long chat title '*5)
    for width,height in [(153,7),(61,7),(43,7),(35,6),(27,6)]:
        def render(rows):
            assert len(rows)<=height
            lines[:]=[re.sub(r'\033\[[0-9;]*m','',r) for r in rows]
            assert max(map(len,lines))<=width, lines
        lines=[]
        with patch.object(voice,'size',return_value=(width,height)),patch.object(voice,'paint',render):
            voice.recording_screen(chat,18,-21.2,False)
            assert any('Stop and review' in s for s in lines)
            if width==61:
                assert sum(s.count('█')+s.count('░') for s in lines)==44
            voice.review_screen(chat,18)
            assert 'Mic off' in lines[0] and '00:18' in lines[0]
            assert any('Nothing sent yet' in s for s in lines)
            for key,label in (('Space','Listen back'),('Esc','Cancel and discard'),('Enter','Confirm and send'),('D','Direct audio')):
                assert sum(key in s and label in s for s in lines)==1, lines
            if width==61:
                print('\n'.join(lines))
            voice.playback_screen(10,18)
            assert any('Space' in s and 'review' in s for s in lines)
            assert any('Esc' in s and 'discard' in s for s in lines)
    print('All action labels intact in normal and compact layouts.')


if __name__=='__main__':
    check_meter()
    check_menu()
