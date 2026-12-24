"""Проверки источника и ключа для Т4, Т6 и Т7. Позиции вариантов считаются с единицы."""
import re
from model import need, norm


def words(s):
    return re.findall(r'\w+', norm(s))


def terms(s):
    # При сравнении разных падежей оставляем общую основу. Не считаем
    # служебные слова и общие связки самостоятельным доказательством.
    return {w[:5] for w in words(s) if (len(w) >= 4 or w.isdecimal())
            and w not in {'этого', 'после', 'также', 'который', 'которые', 'только',
                          'было', 'были', 'является', 'сначала', 'затем', 'далее'}}


def literal(value, text):
    return bool(words(value)) and (' '+' '.join(words(value))+' ') in (' '+' '.join(words(text))+' ')


def ordered(q):
    return [q['options'][int(i)-1] for i in q['answer']]


def check_single(q, passage):
    answer, = ordered(q)
    need(literal(answer, passage), 'Т4. Скопируй короткий правильный ответ из цитаты без перефразирования.')
    need(not literal(answer, q['stem']), 'Т4. Условие уже содержит правильный ответ.')
    need(not re.search(r'\b(?:один из|одним из|одна из|одной из|одно из|любое из)\b',norm(q['stem'])),
         'Т4. Спроси об одном однозначно заданном факте, а не о любом примере из группы.')
    for i, option in enumerate(q['options'], 1):
        if str(i) in q['answer']:
            continue
        need(not literal(option, passage),
             f'Т4. Вариант «{option}» тоже встречается в цитате. Не превращай элементы перечня в неверные ответы.')
        need(not (literal(option, answer) or literal(answer, option)),
             'Т4. Один вариант включает другой. Уточни варианты ответа.')


def check_single_blind(llm, q, passage):
    """Проверяем каждый вариант отдельно. Модель не видит ключ и другие ответы."""
    labels = ['подтверждён', 'исключён', 'неясно']
    schema = {'type':'object', 'properties':{'оценка':{'type':'string','enum':labels}},
              'required':['оценка'], 'additionalProperties':False}
    verdicts = []
    for option in q['options']:
        reply = llm.ask(
            'Проверь один возможный ответ на вопрос по цитате. Если он верен, в том числе как '
            'синоним или один из подходящих примеров, ставь «подтверждён». Если из факта в цитате '
            'следует, что ответ неверен, ставь «исключён». Простое отсутствие в тексте не доказывает '
            'ошибку. Если сведений мало или есть двусмысленность, ставь «неясно».',
            {'цитата':passage, 'вопрос':q['stem'], 'ответ':option}, schema)
        verdicts.append(reply.get('оценка'))
    for i, verdict in enumerate(verdicts, 1):
        expected = labels[0] if str(i) in q['answer'] else labels[1]
        need(verdict == expected,
             f'Т4. Вариант «{q["options"][i-1]}» — {verdict}. Нужен один доказанный ответ и две исключённые альтернативы.')


def definition(sentence):
    """Находим явно подписанное свойство или определение."""
    m = re.fullmatch(r'([^.:;!?]{2,65}?)(?::|\s+[—–])\s+(.{10,})', sentence)
    if not m or len(m[1].split()) > 7 or re.search(r'\b(?:это|они|следующие|которые)\b',norm(m[1])):
        return None
    return m[1].strip(), m[2].strip()


def definition_groups(text, spans):
    """Три отдельные цитаты. Разрыв в материале завершает группу."""
    group = []
    for span in spans:
        if not span or not definition(text[slice(*span)]):
            group = []
            continue
        group.append(span)
        if len(group) >= 3:
            yield tuple(group[-3:])


def check_pairs(q, parts):
    """Любая пара должна опираться на свою связь в источнике, даже после перемешивания."""
    left, right = q['left'], ordered(q)
    need(len(left) == len(right) == 3, 'Т6. Нужны три пары.')
    need(all(':' not in item and '…' not in item and '...' not in item for item in right),
         'Т6. Не допускаются обрывы слов, подписи с двоеточием и многоточия.')
    definitions = [definition(p) for p in parts]
    if len(parts) == 3 and all(definitions):
        need([words(k) for k, _ in definitions] == list(map(words, left)),
             'Т6. Названия слева должны соответствовать трём заголовкам цитат в исходном порядке.')
        supports = [value for _, value in definitions]
    else:
        # В связном абзаце со списком ролей разделяем предложения и части с новой ролью.
        clauses = [s for p in parts for s in re.split(r'[.;!?\n]+|,\s+(?=\w)', p) if s.strip()]
        supports = []
        for name in left:
            matches = [s for s in clauses if literal(name,s) and
                       sum(literal(other,s) for other in left)==1]
            need(len(matches)==1, f'Т6. Для «{name}» нет отдельного однозначного утверждения в источнике.')
            supports.append(matches[0])
    anchors = [terms(s)-terms(name) for name,s in zip(left,supports)]
    for i, option in enumerate(right):
        other = set().union(*(s for k,s in enumerate(anchors) if k!=i))
        need(terms(option) & (anchors[i]-other),
             f'Т6. У описания для «{left[i]}» нет отличительного признака из его цитаты.')
        need(not re.search(r'\b(?:и|или|для|из|на|при|по|с|в|от|к|без)$',norm(option).rstrip(' .')),
             'Т6. Заверши описание, не обрывай словосочетание.')
    return supports


def check_pairs_blind(llm, q, parts):
    # Не заставляем модель подбирать перестановку по оставшимся буквам.
    # Каждая строка решается отдельно, в том числе при нуле или нескольких совпадениях.
    schema = {'type':'object', 'properties':{str(i):{'type':'boolean'} for i in range(1,4)},
              'required':['1','2','3'], 'additionalProperties':False}
    matrix = []
    for name in q['left']:
        options = {str(n):s for n,s in enumerate(q['options'],1)}
        reply = llm.ask('Для одного понятия независимо проверь каждое из трёх описаний по источнику. '
                        'Верни true только для верных описаний именно этого понятия. Если подходят два, '
                        'пометь оба. Если подходящих нет, все false. Сходства темы недостаточно.',
                        {'источник':parts, 'понятие':name, 'описания':options}, schema)
        need(all(type(reply.get(k)) is bool for k in options), 'Т6. Не все соответствия проверены.')
        matches = [k for k in options if reply[k]]
        need(len(matches)==1, f'Т6. Для «{name}» подтверждено описаний: {len(matches)}. Нужно одно.')
        matrix.extend(matches)
    need(len(set(matrix))==3 and matrix==q['answer'], 'Т6. По источнику пары неоднозначны или не совпадают с ключом.')


# Требуем не просто слова «порядок» или «последовательно», а три явно связанные позиции.
FIRST = r'сначала|вначале|сперва|первым делом|в первую очередь'
NEXT = r'затем|далее|потом|после этого|после чего|вслед за этим|наконец|в конце|в завершение|в последнюю очередь'
MARKER = re.compile(r'\b('+FIRST+'|'+NEXT+r')\b')
CONDITION = re.compile(r'^(?:без|при|если|когда|в случае|пока|для|чтобы|с целью|вместо|по мере|несмотря|лишь|только|иначе|или|в отсутствие)\b')
ACTION = re.compile(r'\b[а-яё]{2,}(?:ть|ться|ти|чь|ют|ут|ат|ят|ет|ит|ются|утся|ятся|атся|йте|ите|ьте)\b')


def action(text):
    text = norm(text).strip(' ,.—–-:;')
    return not CONDITION.search(text) and bool(ACTION.search(text))


def sequence_steps(passage):
    """Возвращает только три действия одного явного процесса, в порядке источника."""
    text = norm(passage)
    markers = list(MARKER.finditer(text))
    if len(markers)!=3 or not re.fullmatch(FIRST,markers[0][1]):
        return []
    if any(re.fullmatch(FIRST,m[1]) for m in markers[1:]):
        return []
    steps = []
    for i, marker in enumerate(markers):
        stop = markers[i+1].start() if i<2 else len(text)
        part = text[marker.end():stop].strip(' ,.;:—–-')
        if re.search(r'[.!?;]\s+\w|\b(?:либо|или|если|иначе)\b',part) or not action(part):
            return []
        steps.append(part)
    return steps


def check_order(q, parts):
    options = ordered(q)
    need(len(options)==3, 'Т7. Нужно ровно три этапа.')
    history = q.get('kind')=='хронология'
    if len(parts)==3:
        # Порядок трёх пронумерованных этапов дополнительно сверяется в assess().
        steps = parts
    else:
        steps = sequence_steps(parts[0]) if len(parts)==1 and not history else []
    need(len(steps)==3, 'Т7. Нет трёх явно упорядоченных действий или этапов.')
    anchors = [terms(s) for s in steps]
    for i, value in enumerate(options):
        need(not CONDITION.search(norm(value)) and (history or action(value)),
             'Т7. Условие, свойство или результат нельзя выдавать за отдельное действие.')
        other = set().union(*(s for k,s in enumerate(anchors) if k!=i))
        need(terms(value) & (anchors[i]-other),
             f'Т7. Для позиции {i+1} нужен собственный признак соответствующего шага из источника.')
