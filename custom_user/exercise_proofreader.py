# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals
import re
import difflib

# Regex patterns for HTML tag protection
TAG_RE = re.compile(r'(<[^>]+>)')


def _protect_html_tags(text):
    """
    Splits text into chunks of (is_tag, chunk).
    Ensures that text manipulation only touches text content, NOT HTML tag names or attributes.
    """
    parts = []
    last_end = 0
    for m in TAG_RE.finditer(text):
        if m.start() > last_end:
            parts.append((False, text[last_end:m.start()]))
        parts.append((True, m.group(0)))
        last_end = m.end()
    if last_end < len(text):
        parts.append((False, text[last_end:]))
    return parts


def replace_outer_quotes(text):
    """
    Replaces straight quotes "..." with Russian guillemets «...» ONLY at top-level.
    Preserves straight quotes inside existing guillemets (e.g. «"Я" бывают разными»).
    Never generates nested or consecutive guillemets like ««...»».
    """
    pattern = re.compile(r'"([^"\n\r]+)"')
    result = []
    last_idx = 0
    changed = False

    for m in pattern.finditer(text):
        start, end = m.span()
        prefix = text[:start]
        inner = m.group(1)

        # Track guillemet nesting depth up to start
        depth = 0
        for ch in prefix:
            if ch == '«':
                depth += 1
            elif ch == '»':
                if depth > 0:
                    depth -= 1

        is_inside = (depth > 0)
        adj_before = (start > 0 and text[start - 1] in '«»')
        adj_after = (end < len(text) and text[end] in '«»')
        has_guillemets_inside = ('«' in inner or '»' in inner)

        result.append(text[last_idx:start])
        if not is_inside and not adj_before and not adj_after and not has_guillemets_inside:
            result.append('«' + inner + '»')
            changed = True
        else:
            result.append(m.group(0))
        last_idx = end

    result.append(text[last_idx:])
    return "".join(result), changed


def fix_typography(text):
    """
    Applies typography rules:
    - Straight quotes "..." to Russian guillemets «...» (top level only, preserving internal quotes)
    - Space-padded hyphens ' - ' to em-dash ' — '
    """
    reasons = []

    # 0. Suffixes/prefixes with accidental space after hyphen: 'на - ayer' -> 'на -ayer', ', - ondre' -> ', -ondre'
    if re.search(r'(\b(?:на|оканчивающихся\s+на|заканчивающихся\s+на|заканчивается\s+на|суффикс)\s+)-\s+([a-zа-яё]+)\b', text, re.IGNORECASE):
        text = re.sub(r'(\b(?:на|оканчивающихся\s+на|заканчивающихся\s+на|заканчивается\s+на|суффикс)\s+)-\s+([a-zа-яё]+)\b', r'\1-\2', text, flags=re.IGNORECASE)
    if re.search(r'([,\(\[\{]\s*)-\s+([a-zа-яё]+)\b', text, re.IGNORECASE):
        text = re.sub(r'([,\(\[\{]\s*)-\s+([a-zа-яё]+)\b', r'\1-\2', text, flags=re.IGNORECASE)

    # 1. Hyphens to Em-Dashes (space-padded only, avoiding intra-word hyphens like 'quelque-chose')
    if re.search(r'(?<=\S)\s+-\s+(?=\S)', text):
        text = re.sub(r'(?<=\S)\s+-\s+(?=\S)', ' — ', text)
        reasons.append(('тире', 'Замена дефиса с пробелами на длинное тире (« — »)'))

    # Hyphen without space before Russian gloss in vocabulary notes: "droit de quelqu'un- быть" -> "droit de quelqu'un — быть"
    if re.search(r'([a-zA-Z\'])-(\s+[а-яёА-ЯЁ])', text):
        text = re.sub(r'([a-zA-Z\'])-(\s+[а-яёА-ЯЁ])', r'\1 —\2', text)
        reasons.append(('тире', 'Заменен дефис на длинное тире (« — »)'))

    # 2. Quotation marks: straight quotes to Russian guillemets «...»
    if '"' in text:
        text, q_changed = replace_outer_quotes(text)
        if q_changed:
            reasons.append(('кавычки', 'Замена прямых кавычек на кавычки-ёлочки («...»)'))

    # 3. Double spaces between words
    if re.search(r'(?<=\S) {2,}(?=\S)', text):
        text = re.sub(r'(?<=\S) {2,}(?=\S)', ' ', text)
        reasons.append(('пробел', 'Удален лишний двойной пробел'))

    # 4. French-style space before punctuation in Russian text (excluding smileys/emoticons like :), ;-), ;), :D)
    pat_space_punct = r'([а-яёА-ЯЁ])\s+([!?:;])(?!\s*[-–—]?[)(\]\[DpP/\\oO3>])'
    if re.search(pat_space_punct, text):
        text = re.sub(pat_space_punct, r'\1\2', text)
        reasons.append(('пробел', 'Удален лишний пробел перед знаком препинания'))

    return text, reasons


def fix_abbreviations_and_spacing(text):
    """
    Fixes abbreviations, missing spaces, and informal abbreviations:
    - Missing space after comma between Russian words: 'помните,что' -> 'помните, что'
    - 'т.е.' -> 'т. е.', 'т.д.' -> 'т. д.', 'т.п.' -> 'т. п.', 'т.к.' -> 'т. к.'
    - 'ед.ч.' -> 'ед. ч.', 'мн.ч.' -> 'мн. ч.', 'ед.числа' -> 'ед. числа', 'мн.числа' -> 'мн. числа'
    - 'н-р,' -> 'например,'
    - 'женск.' / 'муж.' expansions where appropriate
    - Numeral affixes: 'во 2м лице' -> 'во 2-м лице', '1-ый' -> '1-й', '1-ом' -> '1-м', '2ой' -> '2-й'
    """
    reasons = []

    # Missing space after comma between Russian words
    if re.search(r'([а-яёА-ЯЁ]),([а-яёА-ЯЁ])', text):
        text = re.sub(r'([а-яёА-ЯЁ]),([а-яёА-ЯЁ])', r'\1, \2', text)
        reasons.append(('пробел', 'Добавлен пробел после запятой'))

    # Space after dot after closing parenthesis: ).Слово -> ). Слово
    if re.search(r'\)\.([А-ЯЁ])', text):
        text = re.sub(r'\)\.([А-ЯЁ])', r'). \1', text)
        reasons.append(('пробел', 'Добавлен пробел после точки перед новым предложением'))

    # Spaces in standard abbreviations (valid linguistic abbreviations: ед. ч., мн. ч., ед. числа, мн. числа, etc.)
    abbrevs = [
        (r'\bт\.е\.', 'т. е.', 'т. е.'),
        (r'\bт\.д\.', 'т. д.', 'т. д.'),
        (r'\bт\.п\.', 'т. п.', 'т. п.'),
        (r'\bт\.к\.', 'т. к.', 'т. к.'),
        (r'\bед\.ч\.', 'ед. ч.', 'ед. ч.'),
        (r'\bмн\.ч\.', 'мн. ч.', 'мн. ч.'),
        (r'\bед\.числа\b', 'ед. числа', 'ед. числа'),
        (r'\bмн\.числа\b', 'мн. числа', 'мн. числа'),
        (r'\bед\.число\b', 'ед. число', 'ед. число'),
        (r'\bмн\.число\b', 'мн. число', 'мн. число'),
        (r'\bед\.числе\b', 'ед. числе', 'ед. числе'),
        (r'\bмн\.числе\b', 'мн. числе', 'мн. числе'),
        (r'\bн-р,\s*', 'например, ', 'например'),
    ]
    for pat, repl, label in abbrevs:
        if re.search(pat, text):
            text = re.sub(pat, repl, text)
            reasons.append((label, 'Исправлен пробел в сокращении «%s»' % repl.strip()))

    # Expansion of awkward/stylistically non-standard truncated abbreviations (e.g. «единств. числа»)
    for pat, repl in [
        (r'\bединств?\.\s*числа\b', 'единственного числа'),
        (r'\bединств?\.\s*число\b', 'единственное число'),
        (r'\bединств?\.\s*числе\b', 'единственном числе'),
        (r'\bмножеств?\.\s*числа\b', 'множественного числа'),
        (r'\bмножеств?\.\s*число\b', 'множественное число'),
        (r'\bмножеств?\.\s*числе\b', 'множественном числе'),
    ]:
        if re.search(pat, text, re.IGNORECASE):
            text = re.sub(pat, repl, text, flags=re.IGNORECASE)
            reasons.append(('сокращение', 'Раскрыто нелепое сокращение -> «%s»' % repl))

    # French language informal abbreviation
    if re.search(r'\bв[о]?\s+франц\.\s*яз\.?', text, re.IGNORECASE):
        text = re.sub(r'\bв[о]?\s+франц\.\s*яз\.?', 'во французском языке', text, flags=re.IGNORECASE)
        reasons.append(('франц.', 'Раскрыто сокращение «во франц.яз.» -> «во французском языке»'))

    # Person affix in Russian: '1 лица' -> '1-го лица', '3 лице' -> '3-м лице'
    for pat, repl in [
        (r'\b([123])\s+лица\b', r'\1-го лица'),
        (r'\b([123])\s+лице\b', r'\1-м лице'),
    ]:
        if re.search(pat, text, re.IGNORECASE):
            text = re.sub(pat, repl, text, flags=re.IGNORECASE)
            reasons.append(('наращение', 'Исправлено наращение числительного'))

    # Abbreviations expansion
    if re.search(r'\bженск\.\s*роде\b', text, re.IGNORECASE):
        text = re.sub(r'\bженск\.\s*роде\b', 'женском роде', text, flags=re.IGNORECASE)
        reasons.append(('женск.', 'Раскрыто сокращение «женск. роде» -> «женском роде»'))
    if re.search(r'\bженск\.\s*рода\b', text, re.IGNORECASE):
        text = re.sub(r'\bженск\.\s*рода\b', 'женского рода', text, flags=re.IGNORECASE)
        reasons.append(('женск.', 'Раскрыто сокращение «женск. рода» -> «женского рода»'))
    if re.search(r'\bженск\.\s*род\b', text, re.IGNORECASE):
        text = re.sub(r'\bженск\.\s*род\b', 'женский род', text, flags=re.IGNORECASE)
        reasons.append(('женск.', 'Раскрыто сокращение «женск. род» -> «женский род»'))
    if re.search(r'\bженск\.\b', text, re.IGNORECASE):
        text = re.sub(r'\bженск\.\b', 'женского рода', text, flags=re.IGNORECASE)
        reasons.append(('женск.', 'Раскрыто сокращение «женск.» -> «женского рода»'))

    if re.search(r'\bмуж\.\s*роде\b', text, re.IGNORECASE):
        text = re.sub(r'\bмуж\.\s*роде\b', 'мужском роде', text, flags=re.IGNORECASE)
        reasons.append(('муж.', 'Раскрыто сокращение «муж. роде» -> «мужском роде»'))
    if re.search(r'\bмуж\.\s*рода\b', text, re.IGNORECASE):
        text = re.sub(r'\bмуж\.\s*рода\b', 'мужского рода', text, flags=re.IGNORECASE)
        reasons.append(('муж.', 'Раскрыто сокращение «муж. рода» -> «мужского рода»'))
    if re.search(r'\bмуж\.\s*род\b', text, re.IGNORECASE):
        text = re.sub(r'\bмуж\.\s*род\b', 'мужской род', text, flags=re.IGNORECASE)
        reasons.append(('муж.', 'Раскрыто сокращение «муж. род» -> «мужской род»'))

    if re.search(r'\bфранц\.\s*языке\b', text, re.IGNORECASE):
        text = re.sub(r'\bфранц\.\s*языке\b', 'французском языке', text, flags=re.IGNORECASE)
        reasons.append(('франц.', 'Раскрыто сокращение «франц. языке» -> «французском языке»'))
    if re.search(r'\bфранц\.\s*язык\b', text, re.IGNORECASE):
        text = re.sub(r'\bфранц\.\s*язык\b', 'французский язык', text, flags=re.IGNORECASE)
        reasons.append(('франц.', 'Раскрыто сокращение «франц. язык» -> «французский язык»'))

    if re.search(r'\bангл\.\s*языке\b', text, re.IGNORECASE):
        text = re.sub(r'\bангл\.\s*языке\b', 'английском языке', text, flags=re.IGNORECASE)
        reasons.append(('англ.', 'Раскрыто сокращение «англ. языке» -> «английском языке»'))
    if re.search(r'\bангл\.\s*язык\b', text, re.IGNORECASE):
        text = re.sub(r'\bангл\.\s*язык\b', 'английский язык', text, flags=re.IGNORECASE)
        reasons.append(('англ.', 'Раскрыто сокращение «англ. язык» -> «английский язык»'))

    # Numeral affixes with noun: e.g. 'во 2м лице' -> 'во 2-м лице'
    if re.search(r'\b(\d+)\s*м\s+(лице|классе|уроке|упражнении|году|веке)\b', text, re.IGNORECASE):
        text = re.sub(r'\b(\d+)\s*м\s+(лице|классе|уроке|упражнении|году|веке)\b', r'\1-м \2', text, flags=re.IGNORECASE)
        reasons.append(('наращение', 'Исправлено наращение числительного (например, «2-м» вместо «2м»)'))

    for pat, repl in [
        (r'\b(\d+)-(?:ый|ой|ий)\b', r'\1-й'),
        (r'\b(\d+)-(?:ая|яя)\b', r'\1-я'),
        (r'\b(\d+)-(?:ое|ее)\b', r'\1-е'),
        (r'\b(\d+)-(?:ые|ие)\b', r'\1-е'),
        (r'\b(\d+)-(?:ым|им)\b', r'\1-м'),
        (r'\b(\d+)-(?:ом|ем)\b', r'\1-м'),
        (r'\b(\d+)(?:ый|ой|ий)\b', r'\1-й'),
    ]:
        sub_text = re.sub(pat, repl, text)
        if sub_text != text:
            text = sub_text
            reasons.append(('наращение', 'Исправлено наращение числительного'))

    return text, reasons


def fix_grammar_and_punctuation(text):
    """
    Fixes grammar, punctuation, and common typos:
    - 'также как' / 'так же как' -> 'так же, как'
    - Missing comma before 'как в примере' (ONLY if not preceded by dash, comma, colon, dot, etc.)
    - Missing comma before 'как и' (ONLY if not preceded by dash, comma, colon, dot, etc.)
    - 'в течении' (времени) -> 'в течение'
    - 'сответствие' -> 'соответствие'
    """
    reasons = []

    # 1. 'также' vs 'так же' before 'как':
    if re.search(r'\bтакже,\s*как\b', text, re.IGNORECASE):
        text = re.sub(r'\bтакже,\s*как\b', 'так же, как', text, flags=re.IGNORECASE)
        reasons.append(('так же', 'Замена слитного «также» на раздельное «так же» перед «как»'))
    elif re.search(r'\bтакже\s+как\b', text, re.IGNORECASE):
        text = re.sub(r'\bтакже\s+как\b', 'так же, как', text, flags=re.IGNORECASE)
        reasons.append(('так же, как', 'Замена «также как» на «так же, как» с запятой'))
    elif re.search(r'\bтак\s+же\s+как\b', text, re.IGNORECASE):
        text = re.sub(r'\bтак\s+же\s+как\b', 'так же, как', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая между «так же» и «как»'))

    # 2. Comma before 'как в примере':
    if re.search(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+как\s+в\s+примере\b', text, re.IGNORECASE):
        text = re.sub(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+как\s+в\s+примере\b', r'\1, как в примере', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая перед оборотом «как в примере»'))

    # 3. Comma before 'так же, как в примере' if missed before 'так же':
    if re.search(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+так\s+же,\s*как\s+в\s+примере\b', text, re.IGNORECASE):
        text = re.sub(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+так\s+же,\s*как\s+в\s+примере\b', r'\1, так же, как в примере', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая перед оборотом «так же, как в примере»'))

    # 4. Comma before 'как и':
    if re.search(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+как\s+и\b', text, re.IGNORECASE):
        text = re.sub(r'([^\s,;:\.!?…—–\-\―\‒\−\(\[«"])\s+как\s+и\b', r'\1, как и', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая перед «как и»'))

    # 5. Comma after introductory 'например': '(например manger)' -> '(например, manger)'
    if re.search(r'\(\s*например\s+([a-zA-Z«])', text, re.IGNORECASE):
        text = re.sub(r'\(\s*например\s+([a-zA-Z«])', r'(например, \1', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая после вводного слова «например»'))

    # 6. Repeating conjunctions: 'и то, и другое', 'и одно, и другое'
    if re.search(r'\b(и\s+(?:то|одно))\s+(и\s+(?:другое|это))\b', text, re.IGNORECASE):
        text = re.sub(r'\b(и\s+(?:то|одно))\s+(и\s+(?:другое|это))\b', r'\1, \2', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая между повторяющимися союзами «и ..., и ...»'))

    # Repeating conjunctions with prepositions: 'и про город, и про страну', 'и в устной, и в письменной'
    pat_rep_prep = r'\b(и\s+(?:в|на|с|со|к|по|о|об|обо|про|для|от|до|из)\s+[\w«»-]+(?:\s+[\w«»-]+)?)\s+(и\s+(?:в|на|с|со|к|по|о|об|обо|про|для|от|до|из)\s+)'
    if re.search(pat_rep_prep, text, re.IGNORECASE):
        text = re.sub(pat_rep_prep, r'\1, \2', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая между повторяющимися союзами «и ..., и ...»'))

    # Repeating keyword: 'и глагол rendre, и глагол faire'
    if re.search(r'\b(и\s+глагол\s+[\w«»-]+)\s+(и\s+глагол\s+)', text, re.IGNORECASE):
        text = re.sub(r'\b(и\s+глагол\s+[\w«»-]+)\s+(и\s+глагол\s+)', r'\1, \2', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая между «и глагол ..., и глагол ...»'))

    # Double conjunction: 'как в ..., так и в ...'
    if re.search(r'\b(как\s+(?:в\s+)?[\w«»-]+(?:\s+[\w«»-]+)?)\s+(так\s+и\b)', text, re.IGNORECASE):
        text = re.sub(r'\b(как\s+(?:в\s+)?[\w«»-]+(?:\s+[\w«»-]+)?)\s+(так\s+и\b)', r'\1, \2', text, flags=re.IGNORECASE)
        reasons.append(('запятая', 'Добавлена запятая перед «так и» в обороте «как ..., так и ...»'))

    # 6. Common spelling and grammatical errors
    if re.search(r'\bпачаться\b', text, re.IGNORECASE):
        text = re.sub(r'\bпачаться\b', 'пачкаться', text, flags=re.IGNORECASE)
        reasons.append(('опечатка', 'Исправлена опечатка «пачаться» -> «пачкаться»'))

    if re.search(r'\bимееющ', text, re.IGNORECASE):
        text = re.sub(r'\bимееющ', 'имеющ', text, flags=re.IGNORECASE)
        reasons.append(('опечатка', 'Исправлена опечатка «имееющие» -> «имеющие»'))

    if re.search(r'\bв\s+в\s+составных\b', text, re.IGNORECASE):
        text = re.sub(r'\bв\s+в\s+составных\b', 'в составных', text, flags=re.IGNORECASE)
        reasons.append(('повтор', 'Удален дублирующийся предлог «в в» -> «в»'))

    if re.search(r'\bне\s+возвратной\s+форме\b', text, re.IGNORECASE):
        text = re.sub(r'\bне\s+возвратной\s+форме\b', 'невозвратной форме', text, flags=re.IGNORECASE)
        reasons.append(('орфография', 'Исправлено слитное написание «невозвратной форме»'))

    if re.search(r'\bглаголы\s+исключения\b', text, re.IGNORECASE):
        text = re.sub(r'\bглаголы\s+исключения\b', 'глаголы-исключения', text, flags=re.IGNORECASE)
        reasons.append(('дефис', 'Добавлен дефис в «глаголы-исключения»'))

    if re.search(r'\bпо\s+началу\s+многих\b', text, re.IGNORECASE):
        text = re.sub(r'\bпо\s+началу\s+многих\b', 'поначалу многих', text, flags=re.IGNORECASE)
        reasons.append(('орфография', 'Исправлено слитное написание «поначалу»'))

    if re.search(r'\bпарадигмы\s+спряжение\b', text, re.IGNORECASE):
        text = re.sub(r'\bпарадигмы\s+спряжение\b', 'парадигмы спряжения', text, flags=re.IGNORECASE)
        reasons.append(('грамматика', 'Исправлено падежное окончание «парадигмы спряжения»'))

    if re.search(r'\bможет\s+относится\b', text, re.IGNORECASE):
        text = re.sub(r'\bможет\s+относится\b', 'может относиться', text, flags=re.IGNORECASE)
        reasons.append(('грамматика', 'Исправлено «-тся» -> «-ться» (инфинитив: может относиться)'))

    if re.search(r'\bдолжен\s+стоят\b', text, re.IGNORECASE):
        text = re.sub(r'\bдолжен\s+стоят\b', 'должен стоять', text, flags=re.IGNORECASE)
        reasons.append(('опечатка', 'Исправлено «должен стоят» -> «должен стоять»'))

    if re.search(r'\bв течении\b(?=\s+(?:дня|недели|месяца|года|урока|времени|минуты|часа|двух|трех|нескольких))', text, re.IGNORECASE):
        text = re.sub(r'\bв течении\b(?=\s+(?:дня|недели|месяца|года|урока|времени|минуты|часа|двух|трех|нескольких))', 'в течение', text, flags=re.IGNORECASE)
        reasons.append(('в течение', 'Исправлено «в течении» -> «в течение» (временной предлог)'))

    if re.search(r'\bсответстви[еяю]\b', text, re.IGNORECASE):
        text = re.sub(r'\bсответстви', 'соответстви', text, flags=re.IGNORECASE)
        reasons.append(('опечатка', 'Исправлена опечатка «сответствие» -> «соответствие»'))

    return text, reasons


COMMON_FRENCH_VERBS = {
    'avoir', 'être', 'faire', 'aller', 'venir', 'dire', 'voir', 'savoir', 'pouvoir',
    'vouloir', 'devoir', 'prendre', 'mettre', 'donner', 'falloir', 'trouver', 'rendre',
    'parler', 'aimer', 'passer', 'croire', 'demander', 'rester', 'répondre', 'entendre',
    'penser', 'arriver', 'connaître', 'partir', 'recevoir', 'servir', 'tenir', 'avancer',
    'commencer', 'manger', 'partager', 'bouger', 'placer', 'lancer', 'annoncer', 'appeler',
    'jeter', 'payer', 'essayer', 'envoyer', 'nettoyer', 'essuyer', 'dormir', 'sortir',
    'sentir', 'mentir', 'servir', 'vivre', 'suivre', 'mourir', 'ouvrir', 'offrir',
    'souffrir', 'découvrir', 'courir', 'rire', 'sourire', 'conduire', 'traduire',
    'produire', 'construire', 'détruire', 'cuire', 'nuire', 'lire', 'élire', 'interdire',
    'écrire', 'décrire', 'inscrire', 'boire', 'croire', 'prévoir', 'revoir', 'asseoir',
    'se promener', "s'occuper", "s'asseoir", 'se lever', 'se laver', 'se coucher',
    'se réveiller', 'se souvenir', 'se tromper', 'se dépêcher', "s'habiller",
    'se brosser', 'se raser', 'se coiffer', 'apercevoir', 'décevoir', 'concevoir',
    'promettre', 'permettre', 'admettre', 'soumettre', 'transmettre', 'remettre',
    'reconnaître', 'paraître', 'disparaître', 'revenir', 'devenir', 'intervenir',
    'prévenir', 'parvenir', 'convenir', 'obtenir', 'retenir', 'appartenir', 'soutenir',
    'maintenir', 'comprendre', 'apprendre', 'surprendre', 'reprendre',
}

VERB_PAT = re.compile(
    r'\b(?P<prefix>глагол(?:а|у|е|ом|ы)?)\s+'
    r'(?P<q1>[«"]?)'
    r'(?P<verb>(?:se\s+|s\')?[a-zàâéèêëîïôùûüç\'-]+)'
    r'(?P<q2>[»"]?)'
    r'(?P<suffix>(?:\s+и\s+[«"]?(?:se\s+|s\')?[a-zàâéèêëîïôùûüç\'-]+[»"]?)?)\b',
    re.IGNORECASE
)


def highlight_key_verbs(text):
    """
    Highlights ONLY key central French verbs after 'глагол...' with strict moderation:
    e.g. 'глагола croire' -> 'глагола <span class="text-warning"><i><b>croire</b></i></span>'
    Never overloads texts; targets only primary verbs being trained in the exercise.
    """
    reasons = []

    def _replace_verb(m):
        pfx = m.group('prefix')
        q1 = m.group('q1') or ''
        v1 = m.group('verb')
        q2 = m.group('q2') or ''
        sfx = m.group('suffix') or ''

        v1_clean = v1.strip().lower()
        if v1_clean not in COMMON_FRENCH_VERBS and not v1_clean.endswith(('er', 'ir', 're')):
            return m.group(0)

        res = pfx + ' '
        if q1:
            res += q1
        res += '<span class="text-warning"><i><b>' + v1.strip() + '</b></i></span>'
        if q2:
            res += q2

        if sfx and ' и ' in sfx:
            parts = sfx.split(' и ')
            v2_raw = parts[1].strip()
            v2_clean = v2_raw.strip('«»"').lower()
            if v2_clean in COMMON_FRENCH_VERBS or v2_clean.endswith(('er', 'ir', 're')):
                q2_1 = '«' if '«' in v2_raw else ('"' if '"' in v2_raw else '')
                q2_2 = '»' if '»' in v2_raw else ('"' if '"' in v2_raw else '')
                res += ' и ' + q2_1 + '<span class="text-warning"><i><b>' + v2_clean + '</b></i></span>' + q2_2
            else:
                res += sfx
        elif sfx:
            res += sfx

        reasons.append(('выделение', 'Выделен ключевой французский глагол: «%s»' % v1.strip()))
        return res

    new_text = VERB_PAT.sub(_replace_verb, text)
    return new_text, reasons


def fix_sentence_end(text, field=None):
    """
    Ensures complete Russian sentences in task texts and feedback end with proper punctuation.
    - Replaces dangling colons at the very end of sentences with a period.
    - Adds missing terminal period to complete sentences.
    - Protects smileys (:) ;) :D etc.), headings, HTML tags, and sentences ending with .) !) ?)
    """
    if field in ('titel', 'untertitel'):
        return text, []

    t = text.rstrip()
    if not t:
        return text, []
    reasons = []

    # 1. Trailing dangling colon at end of Russian sentence
    if re.search(r'[а-яёА-ЯЁ»\)]\s*:$', t):
        t = re.sub(r'\s*:$', '.', t)
        reasons.append(('двоеточие', 'Заменено висящее двоеточие в конце предложения на точку'))
        return t, reasons

    # 2. Exclude smileys at end (:), ;-), :D, etc.)
    if re.search(r'[:;]-?[\)\(DpP/\\oO3>]$', t):
        return text, reasons

    # Exclude HTML closing tags at end (</ol>, </div>, <br>, etc.)
    if re.search(r'</[a-zA-Z0-9]+>$', t) or t.endswith('>'):
        return text, reasons

    # Exclude text that already ends with terminal punctuation (. ! ? … or .) !) ?) .» !» ?»)
    if re.search(r'[\.\!\?\…]\s*[\)»]?$', t):
        return text, reasons

    # Must contain Russian letters
    if not re.search(r'[а-яёА-ЯЁ]', t):
        return text, reasons

    # If field is tasktext or feedback, OR starts with capital Russian letter
    if field in ('tasktext', 'feedback') or re.match(r'^(?:<[^>]+>)*[А-ЯЁ]', t):
        # Match ends with Russian/Latin word, digit, or quote/paren without terminal punctuation
        if re.search(r'([а-яёА-ЯЁa-zA-Z0-9»\)])$', t):
            t = t + '.'
            reasons.append(('точка', 'Добавлена точка в конце предложения'))

    return t, reasons


def proofread_text(original_text, field=None):
    """
    Main entrypoint to proofread an exercise text field.
    Protects HTML tags and processes only human-readable text parts.
    Returns: (suggested_text, list_of_reasons)
    """
    if not original_text or not original_text.strip():
        return original_text, []

    # Replace HTML tags with private Unicode placeholders
    tag_map = {}
    def _save_tag(m):
        idx = len(tag_map)
        token = '\ue000TAG_%d\ue001' % idx
        tag_map[token] = m.group(0)
        return token

    masked_text = TAG_RE.sub(_save_tag, original_text)

    # 1. Typography
    t1, r1 = fix_typography(masked_text)
    # 2. Abbreviations & spacing
    t2, r2 = fix_abbreviations_and_spacing(t1)
    # 3. Grammar & punctuation
    t3, r3 = fix_grammar_and_punctuation(t2)
    # 4. Moderate key verb highlighting
    t4, r4 = highlight_key_verbs(t3)
    # 5. Sentence end (period / dangling colon)
    t5, r5 = fix_sentence_end(t4, field=field)

    all_reasons = r1 + r2 + r3 + r4 + r5

    # Restore HTML tags
    suggested = t5
    for token, orig_tag in tag_map.items():
        suggested = suggested.replace(token, orig_tag)

    # De-duplicate reasons by tag
    seen_tags = set()
    deduped_reasons = []
    for tag, desc in all_reasons:
        if tag not in seen_tags:
            seen_tags.add(tag)
            deduped_reasons.append({'tag': tag, 'description': desc})

    return suggested, deduped_reasons


def build_inline_diff_html(orig_text, sugg_text):
    """
    Constructs a visual HTML diff string with <del> and <ins> highlighting words.
    """
    orig_words = re.findall(r'\S+|\s+', orig_text)
    sugg_words = re.findall(r'\S+|\s+', sugg_text)

    matcher = difflib.SequenceMatcher(None, orig_words, sugg_words)
    diff_html = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            diff_html.append("".join(orig_words[i1:i2]))
        elif tag == 'delete':
            deleted = "".join(orig_words[i1:i2])
            diff_html.append('<del class="diff-del">%s</del>' % _escape_html(deleted))
        elif tag == 'insert':
            inserted = "".join(sugg_words[j1:j2])
            diff_html.append('<ins class="diff-ins">%s</ins>' % _escape_html(inserted))
        elif tag == 'replace':
            deleted = "".join(orig_words[i1:i2])
            inserted = "".join(sugg_words[j1:j2])
            diff_html.append('<del class="diff-del">%s</del><ins class="diff-ins">%s</ins>' % (_escape_html(deleted), _escape_html(inserted)))

    return "".join(diff_html)


def _escape_html(s):
    return (s.replace('&', '&amp;')
             .replace('<', '&lt;')
             .replace('>', '&gt;')
             .replace('"', '&quot;')
             .replace("'", '&#039;'))
