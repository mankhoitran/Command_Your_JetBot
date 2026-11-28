from __future__ import print_function

import re
import unicodedata

NUMBERS = {'không': 0, 'một': 1, 'hai': 2, 'ba': 3, 'bốn': 4, 'tư': 4,
           'năm': 5, 'lăm': 5, 'sáu': 6, 'bảy': 7, 'tám': 8, 'chín': 9,
           'mười': 10, 'mười lăm': 15, 'ba mươi': 30, 'bốn mươi lăm': 45,
           'chín mươi': 90, 'một trăm tám mươi': 180}
STOP = {'dừng', 'dừng lại', 'đứng lại', 'đứng im', 'đứng yên', 'khoan', 'khoan đã',
        'khoan khoan', 'khoan dừng lại', 'tắt máy', 'ngừng', 'ngừng lại', 'hủy',
        'hủy lệnh', 'thôi dừng', 'stop', 'halt', 'freeze', 'estop', 'e-stop',
        'dont move', 'do not move', 'cancel'}
PATTERNS = [
    ('forward', r'(?:đi thẳng|tiến lên|tiến|đi|nhích|go forward|move forward|drive forward|forward|go ahead)'),
    ('backward', r'(?:lùi lại|lùi|đi lùi|backward|back up|go back|reverse)'),
    ('left', r'(?:rẽ trái|quay trái|quay sang trái|rẽ sang trái|sang trái|turn left|left)'),
    ('right', r'(?:rẽ phải|quay phải|quay sang phải|rẽ sang phải|sang phải|turn right|right)'),
    ('scan', r'(?:quét phòng|quét xung quanh|nhìn xung quanh|scan the room|scan|look around)'),
    ('explore', r'(?:khám phá|explore|wander)'),
    ('status', r'(?:trạng thái|báo cáo trạng thái|status|report)')]


def analyze_utterance(text):
    t = unicodedata.normalize('NFC', text or '').lower().replace('huỷ', 'hủy').replace('tuỳ', 'tùy')
    t = re.sub(r'(?<!\d)[.,]|[.,](?!\d)|[!?…]', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    t = t.replace('không phẩy năm giây', '0.5 giây').replace('nửa giây', '0.5 giây')
    for word in sorted(NUMBERS, key=len, reverse=True):
        t = re.sub(r'\b' + word + r'\s+(giây|s|mét|m|độ|lần|vòng)\b',
                   lambda m: str(NUMBERS[word]) + ' ' + m.group(1), t)
    t = re.sub(r'(\d+) giây rưỡi', lambda m: str(int(m.group(1)) + .5) + ' giây', t)
    clauses = [c.strip() for c in re.split(r'\b(?:rồi mới|xong rồi|xong thì|sau đó|tiếp theo|kế tiếp|rồi|xong|and then|after that|then)\b', t) if c.strip()]
    neg = bool(re.search(r'\b(?:đừng|không|chớ|chưa|khỏi|bỏ|hủy|à mà thôi|not|never|dont)\b', t))
    stop_text = re.sub(r'^(?:làm ơn|hãy)\s+', '', t)
    stop_text = re.sub(r'(?:\s+(?:nhé|nha|đi))+$', '', stop_text)
    emergency = (len(clauses) == 1 and stop_text in STOP) or bool(re.match(r'^(?:đừng đi nữa|đừng chạy nữa|không đi nữa)\b', t))
    steps = []
    for clause in clauses:
        c = re.sub(r'^(?:(?:à|ờ|ừ|hãy|làm ơn|giúp tôi|giùm tôi|nhé|nha)\s+)+', '', clause)
        c = re.sub(r'(?:\s+(?:đi|nhé|nha|giúp tôi|giùm tôi))+$', '', c)
        if c in STOP:
            steps.append({'act': 'stop'})
            continue
        act = None
        duration = None
        if c in ('quay đầu', 'quay ngược lại'):
            act, duration = 'left', 1.3
        else:
            for candidate, pattern in PATTERNS:
                match = re.match('^' + pattern + r'\b', c)
                if match:
                    rest = c[match.end():].strip()
                    # Only accept the complete bounded grammar, never swallow conditions/objects.
                    if not rest or re.fullmatch(r'(?:\d+(?:\.\d+)?\s*(?:giây|s|độ)|nhẹ|một chút|tí xíu|nhiều|xa hơn|dài)', rest):
                        act = candidate
                        break
        if act is None:
            break
        step = {'act': act}
        if act in ('forward', 'backward', 'left', 'right', 'explore'):
            d = re.search(r'(\d+(?:\.\d+)?)\s*(giây|s|độ)\b', c)
            if d:
                duration = ({45.: .35, 90.: .65, 180.: 1.30}.get(float(d.group(1)), float(d.group(1))*.65/90) if d.group(2) == 'độ' else float(d.group(1)))
            if duration is None:
                duration = .4 if re.search(r'nhẹ|một chút|tí xíu', c) else (2.2 if re.search(r'nhiều|xa hơn|dài', c) else (1.0 if act == 'forward' else .6))
            step['duration'] = max(.2, min(4., duration))
        steps.append(step)
    complete = bool(clauses) and len(steps) == len(clauses) and not neg
    return dict(raw=text, normalized=t, is_emergency_stop=emergency, has_negation=neg,
                clauses=clauses, offline_steps=steps if complete else [], offline_complete=complete)
