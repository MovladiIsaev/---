"""ИИ-Методист 0.5. Отдельный модуль генерации для локальной Qwen3.
Использует действующую базу агента при работе с дисциплинами.
Для проверки создаёт отдельную папку. Готовых ответов здесь нет.
"""
import json, os, random, re, sqlite3, sys, time
from pathlib import Path
import agent as core
import quality
from model import TYPES, Local, norm, need, clean, validate, similar, schema, digest
from documents import key, wording
from pilot import TEXT

RULE = {
  1: ('term', 'В term укажи одно ключевое слово или короткое словосочетание, которое проверяет понимание понятия или функции. Исключи заголовки, общие слова и обороты речи. Скопируй его точно в той форме, в которой оно встречается в выбранном предложении. Программа заменит его пропуском. Выбери однозначно восстанавливаемый термин.'),
  2: ('stem criterion1 criterion2 criterion3 example', 'Выбери явление, правило или ситуацию. В stem задай вопрос, который требует объяснения с тремя отдельными проверяемыми деталями. Запрашивай ровно те детали, которые будешь оценивать. Не начисляй баллы за повтор вопроса. В criterion1, criterion2 и criterion3 запиши три самостоятельных конкретных факта ответа, по одному баллу за каждый. Не оценивай стиль, полноту и порядок списка. В example ответь на вопрос, включи эти три факта и ничего не додумывай.'),
  3: ('stem truth', 'В stem запиши одно простое проверяемое утверждение об одном факте. Исключи два независимых утверждения в одной фразе. Предпочти факт, для которого ещё нет вопроса. Если оно следует из текста, укажи truth=Да. Если текст его прямо опровергает, укажи truth=Нет.'),
  4: ('stem correct wrong1 wrong2', 'Спроси об одном однозначно заданном значении или признаке. Если дано число с единицей измерения, спроси о нём с указанием контекста и точности. В correct дословно скопируй краткий ответ из цитаты. В wrong1 и wrong2 дай два сопоставимых, однозначно исключённых фактом ответа, сохрани единицы измерения. Не используй другие примеры из перечня, синонимы и частично верные ответы. Не включай ответ в вопрос.'),
  5: ('correct1 correct2 wrong1 wrong2', 'Начало условия запишет программа. Каждый вариант должен выражать ровно один факт, без перечней и перечисления ролей. Выбери четыре разных факта из связного фрагмента. Два передай верно в correct1 и correct2, а в wrong1 и wrong2 замени по одному существенному признаку так, что текст прямо опровергает каждый из них. Источник должен обосновывать проверку всех четырёх вариантов по отдельности. Избегай двойного отрицания, подсказок и вопросов вида «что неверно».'),
  6: ('left1 right1 left2 right2 left3 right3', 'Выбери три отдельные связи в источнике. Слева дословно скопируй названия или роли, справа дай их разные функции или свойства. Если даны три цитаты, пара с номером i должна следовать именно из цитаты i. Для каждого описания сохрани отличительные слова из своей цитаты. Справа не повторяй названия, не пиши двоеточий, местоимений, обрывков и подсказок. Описание должно подходить только одному названию. Если связи недостаточно ясны, possible=false.'),
  7: ('step1 step2 step3', 'Условие добавит программа. Запиши три разных действия, каждое один раз и в своём поле step1, step2, step3 в правильном порядке без подсказок вроде «сначала» или «затем». У каждого шага должен быть глагол действия и отличительный признак из соответствующей части источника. Условия, следствия, перечисления и свойства не являются действиями. Если этапов меньше трёх, possible=false.')
}
SKILL = ['Восстановить термин','Объяснить явление или решение','Проверить утверждение','Выбрать верный ответ','Различить верные признаки','Сопоставить элементы','Восстановить порядок действий']

def enum(items):
    return {'type':'string','enum':list(items)}

def form(fields):
    return {'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}

def numbered(text):
    """Return original offsets. Do not separate initials from the surname."""
    slices=[]
    start=0
    def add(a,b):
        while a<b and text[a].isspace():a+=1
        while b>a and text[b-1].isspace():b-=1
        if a<b:slices.append((a,b))
    for m in re.finditer(r'[.!?…](?=\s|$)',text):
        stop=m.end()
        if m[0]=='.' and stop<len(text):
            if re.search(r'(?<!\w)(?:[А-ЯЁA-Z]\.){1,4}$|(?<!\w)(?:т\.е|т\.к|напр|рис|табл|им|см|стр|проф|акад|др)\.$',text[max(start,stop-15):stop]):
                continue
        add(start,stop)
        start=stop
    add(start,len(text))
    return slices

def make_form(t):
    fields={'possible':{'type':'boolean'}}
    for k in RULE[t][0].split():
        fields[k]=enum(['Да','Нет']) if k=='truth' else {'type':'string'}
    fields['why']={'type':'string'}
    return form(fields)

def usable_excerpt(s):
    if not 10<=len(s)<=500 or len(re.findall(r'[а-яёa-z]{2,}',s,re.I))<2:return False
    if re.match(r'^(?:[\s#\d.,()–—-]*)(?:дисциплина\b|лекция\s*(?:[№\d:]|$)|тема занятия\b|введение\b|план лекции|цели? занятия|оглавление|содержание\s*:|список литературы|контрольные вопросы|сегодня мы|мы (?:увидим|узнаем|рассмотрим)|наша (?:сегодняшняя )?лекция|в (?:этой|данной) лекции)',norm(s)):
        return False
    return not re.search(r'\bлекция\s*№|\bсегодня мы\b|\bвведение\s*:|\bдисциплина\s*:',norm(s))

def pieces(text):
    # Sequence of eligible sentences. A skipped title breaks a contiguous window.
    spans=[]
    for a,b in numbered(text):
        if b-a>500:
            cuts=[a]+[m.end() for m in re.compile(r';(?=\s)').finditer(text,a,b)]+[b]
            for i,j in zip(cuts,cuts[1:]):
                while i<j and text[i].isspace():i+=1
                spans.append((i,j) if usable_excerpt(text[i:j]) else None)
        else:
            # Several headings can be joined in Word when paragraphs are flattened.
            prefix=re.search(r'^(?:Их|Это|Указанные [а-яё]+) можно [^:]{1,70}:\s+(?=[А-ЯЁ][^:]{2,50}:)',text[a:b])
            if prefix:a+=prefix.end()
            spans.append((a,b) if usable_excerpt(text[a:b]) else None)
    return spans

def chronology(text,spans):
    """Three consecutive explicit stages of the same kind."""
    order={'перв':1,'втор':2,'трет':3,'четверт':4,'пят':5,'шест':6,'седьм':7,'восьм':8,'девят':9,'десят':10}
    pat=r'\b('+'|'.join(order)+r')(?:ый|ий|ое|ье|ая|ой|яя|ее)\s+(поколение|этап|период|стадия|фаза|шаг)\b'
    run=[]
    kind=None
    for span in spans:
        if span is None:continue
        a,b=span
        s=norm(text[a:b])
        m=re.search(pat,s)
        if not m:continue
        current=order[m[1]]
        if not run or m[2]!=kind or current!=run[-1][0]+1:
            run=[]
        kind=m[2]
        run.append((current,span))
        if len(run)>=3:
            seq=tuple(x[1] for x in run[-3:])
            if sum(b-a for a,b in seq)<=500:
                yield ('порядок' if kind=='шаг' else 'хронология',seq)

def passage_score(t,s,count):
    v=norm(s)
    def has(pattern):return bool(re.search(pattern,v))
    intro=has(r'\b(?:не просто|экскурс|трудно переоценить|библией|эпохальн\w*|как двигатель)\b')
    weak=has(r'^(?:он[аи]?|его|ее|их|мы|им|эт[ои]|они|в его|для этого|также|но|тем самым)\b')
    defin=has(r'\b(?:означает|называ\w+|представля\w+|состоит|служит|принцип\w*|предназнач\w+|присваива\w+|обязательно)\b|: | — ')
    problem=has(r'\b(?:проблем\w*|причин\w*|объясня\w*|почему|для того|чтобы|при\s+\w+|позволя\w*|поэтому|вследствие|требовал\w*|привод\w*|если|благодаря)\b')
    named=len(re.findall(r'\b(?:[А-ЯЁA-Z]{2,}|[A-Z]{2,}\d+|[А-ЯЁ][а-яё]{3,})\b',s))
    relation=min(4,s.count('(')+s.count(' — ')+s.count(': ')+s.count('«'))
    q= -(17 if t in (1,3) else 6)*intro-7*weak-4*has(r'^[^.:]{0,40}\b(?:поколение|предыстория)\b')
    if t in (1,3):
        q+=4*defin-abs(len(s)-85)/28-1.6*s.count(',')
        if t==1:q+=4*has(r'\b(?:принцип|означает|называ\w+|присваива\w+)\b')-3*has(r'^(?:поле |пункт )')
        if t==3:q+=3*has(r'\b(?:можно|обязател\w*|вс[её]|нельзя|размеща\w+|запрещ\w*)\b')
    if t==4:
        q+=min(5,named)*1.5+min(3,relation)+3*has(r'\b(?:под руководством|кем|создал\w*|открыл\w*|предложил\w*|разработал\w*|автор\w*|подтвержда\w*)\b')-abs(len(s)-135)/51
        q-=max(0,count-1)*1.7
        # A single measurable fact is preferable to a list of equally valid examples.
        if len(re.findall(r'\b\d+(?:[.,]\d+)?\b',s))==1 and has(r'\b\d+\s*(?:%|лет\b|год\w*|час\w*|минут\w*|секунд\w*|байт\w*|бит\w*|раз\b|метр\w*)'):
            q+=23
        if has(r'\([^()]*,[^()]*,[^()]*\)') or s.count(',')>=3:q-=22
    if t==2:
        q+=min(3,len(re.findall(r'\b(?:проблем\w*|причин\w*|чтобы|требова\w*|поэтому|вследствие|позволя\w*|если)\b',v)))*2+6*problem+2*has(r'\b(?:при|если)\b')-abs(4-count)*1.3-abs(len(s)-315)/90
    if t==5:
        q+=min(4,count)*1.1+min(4,relation)+3*defin-abs(len(s)-335)/67+2*has(r'\b(?:обязател\w*|правил\w*|кодирован\w*|принцип\w*)\b')
    if t==6:
        q+=2*relation+min(6,named)+2*min(3,s.count(','))-abs(len(s)-335)/63
        q+=6*min(3,s.count('» ('))+3*has(r'\b(?:предложил\w*|разработал\w*|изобрел\w*|создал\w*)\b')
        q-=5*has(r'\b(?:трудно переоценить|предыстория)\b')
        q+=5*has(r'\b\w+(?:ет|ит|ют|ят)\b[^.,]{0,46},\s+\w+\s+\w+(?:ет|ит|ют|ят)\b')
    if t==7:
        q+=5*len(re.findall(r'\b(?:сначала|затем|далее|после этого|в конце|наконец|во-первых|в заключение|после чего)\b',v))
        q+=4*has(r'\b(?:по этапам|порядок|поочередно|первым делом|последовательно)\b')
        q-=abs(len(s)-180)/70
    return q

def excerpts(text,t,bank=(),edit=None):
    spans=pieces(text)
    candidates=[]
    used=[s for q in bank if q.get('status') in core.OK for s in q.get('evidence',[q['quote']]) if s in text]
    intervals=[(text.find(x),text.find(x)+len(x)) for x in used if x]
    def include(kind,seq,score):
        parts=tuple(text[a:b] for a,b in seq)
        if not all(usable_excerpt(s) for s in parts) or sum(map(len,parts))>500:return
        if edit:
            overlap=set(roots(edit[0])) & set(roots(' '.join(parts)))
            score+=4*len(overlap)
        if len(text)>500 or t in (1,3):
            score-=sum(15*max(0,min(b,d)-max(a,c))/(b-a) for a,b in seq for c,d in intervals)/len(seq)
        candidates.append((score,kind,seq))
    if t==6:
        for seq in quality.definition_groups(text,spans):include('определения',seq,70)
    if t==7:
        for kind,seq in chronology(text,spans):include(kind,seq,36)
    # Keep short, already coherent source passages intact for the complex forms.
    limit={1:1,2:6,3:1,4:2,5:7,6:6,7:6}[t]
    for start,item in enumerate(spans):
        if not item:continue
        a=item[0]
        for j in range(start,min(start+limit,len(spans))):
            if not spans[j]:break
            b=spans[j][1]
            if b-a>(330 if t in (1,3,4) else 500):break
            s=text[a:b]
            if not usable_excerpt(s):break
            if t in (1,3) and re.search(r'главная [^:]{1,60} проблема:|этой эпохи|данн[оы][йех] (?:объект|случай)|\b(?:не просто|трудно переоценить)\b',norm(s)):continue
            if t==1 and (len(s)<32 or re.search(r'\b(?:предыстория|[а-я]+ поколение|заголовок|тема лекции)\b',norm(s)) or s.endswith((':','?',';'))):continue
            if t==3 and (';' in s or s.endswith('?')):continue
            if t==7 and not quality.sequence_steps(s):continue
            if t in (2,5,6,7) and b-a<60 and len(text)>100:continue
            score=passage_score(t,s,j-start+1)
            if t in (2,5,6,7) and len(text)<=500 and a==0 and b==len(text):score+=40
            include('порядок' if t==7 else 'текст',((a,b),),score)
    # Prefer different facts on retries rather than three nearly identical views.
    selected=[]
    for score,kind,seq in sorted(candidates,key=lambda x:-x[0]):
        if any(seq==old for _,old in selected):continue
        if any(sum(max(0,min(b,d)-max(a,c)) for a,b in seq for c,d in old) >
               .64*min(sum(b-a for a,b in seq),sum(d-c for c,d in old)) for _,old in selected):continue
        selected.append((kind,seq))
        if len(selected)==3:break
    return selected

def text_field(obj,k):
    need(isinstance(obj.get(k),str),'В поле '+k+' нужен текст.')
    val=' '.join(obj[k].split())
    need(val,'Поле '+k+' пустое. Впиши содержательный текст.')
    cap=440 if k=='stem' else 700 if k in ('answer','why','example') else 129 if k=='term' else 200
    need(len(val)<=cap,f'В поле {k} {len(val)} знаков. Сократи до {cap}.')
    return val

def distinct(items, group):
    seen={}
    for pos,value in enumerate(items,1):
        token=norm(value).strip(' .?!,;«»"')
        need(token,f'{group}, поле {pos}. Пустой текст.')
        if token in seen:
            raise ValueError(f'{group}. Элементы {seen[token]} и {pos} совпадают. Сформулируй разные элементы.')
        seen[token]=pos

def plain(value):
    return ' '.join(re.findall(r'\w+',norm(value)))

def contains(sentence,text):
    return bool(plain(sentence)) and (' '+plain(sentence)+' ') in (' '+plain(text)+' ')

def check_overlap(q,others):
    if q['t'] not in (1,3,4):return
    for old in others:
        if old.get('status') not in core.OK or old['t'] not in (1,3,4) or old['t']==q['t']:continue
        one=plain(q['quote']);two=plain(old['quote'])
        if one==two and len(numbered(q['quote']))==1:
            raise ValueError('Один факт уже проверяется в Т'+str(old['t'])+'. Выбери другое предложение.')
        if (old['t']==1 and contains(old['stem'].replace('___',old['answer'][0]),q['stem'])) or (q['t']==1 and contains(q['stem'].replace('___',q['answer'][0]),old['stem'])):
            raise ValueError('Задания подсказывают друг другу ответ на пропуск. Выбери другой факт.')

def roots(line):
    return [word[:5] for word in plain(line).split() if len(word)>=4]

def check_criteria(criteria):
    items=[set(roots(c.rsplit(':',1)[-1])) for c in criteria]
    for i,small in enumerate(items):
        for j,large in enumerate(items):
            if i!=j and len(small)>=2 and small.issubset(large):
                raise ValueError(f'Т2. Критерий {i+1} уже включён в критерий {j+1}. Выдели один самостоятельный признак для каждого балла.')

def hints(items):
    result=[]
    for q in items:
        for other in items:
            if other is q:continue
            visible=[other['stem'],*other['options']]
            clue=''
            if q['t']==3 and len(plain(q['stem']).split())>=3 and any(contains(q['stem'],line) for line in visible):
                clue='утверждение повторено дословно'
            if q['t']==1:
                before,after=q['stem'].split('___',1)
                a=plain(q['answer'][0]);h=(' '.join(plain(before).split()[-1:]+[a]+plain(after).split()[:1])).strip()
                if len(h.split())>=2 and any(contains(h,line) for line in visible):
                    clue='слово из пропуска приведено в том же контексте'
            if q['t']==6:
                for left,no in zip(q['left'],q['answer']):
                    target=q['options'][int(no)-1]
                    if any(contains(left+' '+target,line) for line in visible):
                        clue='готовая пара для сопоставления'
                        break
            if q['t']==4:
                correct=q['options'][int(q['answer'][0])-1]
                related=set(roots(q['stem']))-set(roots(correct))
                if any(contains(correct,line) and len(related.intersection(roots(line)))>=2 for line in visible):
                    clue='ответ на вопрос с одним выбором уже назван'
            if clue:result.append(f"{other.get('id','Т'+str(other['t']))} → {q.get('id','Т'+str(q['t']))}. {clue}.")
    return result

def assess(q, source):
    t=q['t']; stem=norm(q['stem'])
    if t==2:
        check_criteria(q['criteria'])
        need(not re.search(r'\b(?:гарантиру\w*|исключает возможность)\b',norm(q['answer'][0])) or 'гарантиру' in norm(source),
             'Т2. Убери неподтверждённое обещание результата из эталона.')
        need(not any(contains(c,q['stem']) for c in q['criteria']),'Т2. Не начисляй балл за повтор условия.')
    if t==3:
        need(len(numbered(q['quote']))==1 and len(numbered(q['stem']))==1 and not re.search(r';|\b(?:однако|затем|кроме того|помимо этого)\b',stem),
             'Т3. Для одного утверждения выбери один факт из одного предложения, без объединения условий.')
    if t==4:
        need(not re.search(r'\sчто\s*\?$',stem),'Т4. Начни вопрос с вопросительного слова и перепиши на естественном русском языке.')
        quality.check_single(q, ' '.join(evidence(q,source)))
    if t==5:
        for i,option in enumerate(q['options'],1):
            need(option.count(',')<2 and ';' not in option,'Т5. Оставь один короткий факт в каждом варианте, без перечислений.')
            if str(i) not in q['answer']:
                need(not contains(option,source),
                    f'Т5. Неверный вариант {i} буквально приведён в полном источнике. Замени его однозначно ложным утверждением.')
            need(len(numbered(option))==1,'Т5. Сформулируй каждый вариант одним предложением.')
    if t==7:
        parts=evidence(q,source)
        if len(parts)==3:
            need(any(kind==q.get('kind') and [source[a:b] for a,b in seq]==parts
                     for kind,seq in chronology(source,pieces(source))),
                 'Т7. В цитатах нет трёх последовательных этапов одного вида.')
        quality.check_order(q,parts)
        need(not any(contains(x,stem) for x in q['options']),'Т7. Условие перечисляет сами действия. Убери подсказку.')
        need(not any(re.match(r'^(?:сначала|затем|далее|после этого|в конце|наконец|во-первых)\b',norm(x)) for x in q['options']),'Т7. Удали из действий слова, указывающие на очередность.')
    if t==6:
        quality.check_pairs(q,evidence(q,source))
        need(not any(re.search(r'\b(?:их|его|ее|ими|ними|это|него|нее)\b',norm(x)) for x in q['options']),'Т6. Замени местоимение названием объекта. Каждый вариант должен быть понятен самостоятельно.')
        need(all(re.search('[a-zа-яё]',v,re.I) for v in q['left']),'Т6. В левой части нужны три названия, а не номера.')
        need(not re.search(r'(?:^|\s)[1-9][.)]\s',stem),'Т6. Перечень допустим только в полях пар.')
        need(not any(re.match(r'пол\s*:',norm(v)) for v in q['options']),'Т6. Исправь обрезанное слово в описании.')
        for name in q['left']:
            need(':' not in name, 'Т6. Название слева должно быть цельным термином без двоеточий.')
            if len(plain(name))>=3:
                need(not any(contains(name,o) for o in q['options']),'Т6. Справа не повторяй термин из левого столбца. Дай только его функцию или описание.')
    for line in [q['why'],q['stem'],*q['options'],*q['left'],*q['criteria']]:
        need(not re.search(r'[а-яё]{3,}:[а-яё]|\b[а-яё]{5,}:\s*\d+\.',norm(line)),'В тексте оборвано слово либо вставлен номер исходного предложения. Уточни формулировку.')
    return q

def build(raw,t,text,parts,topic,kind='текст'):
    quote=parts[0]
    evidence({'quote':quote,'evidence':parts},text)
    def field(name):return text_field(raw,name)
    opts=[];left=[];crit=[]
    if t==1:
        term=field('term').strip('«»"“”')
        need(usable_excerpt(quote) and len(quote)<=330,'Пропуск в заголовке или вводной фразе недопустим.')
        need(term and len(term.split())<=6 and re.search(r'[a-zа-яё]',term,re.I)
             and norm(term) not in {'это','их','или','и','на','она','его','эти','для','который','которые','должен','должна','можно','введение','лекция','главная','является','был','были','будет','вместе с'},
             'Выбери содержательный термин из предложения.')
        hits=list(re.finditer(r'(?<!\w)'+re.escape(term)+r'(?!\w)',quote,re.I))
        need(len(hits)==1,'Скопируй term из выбранного предложения дословно. Он должен встретиться ровно один раз.')
        match=hits[0];ans=[match.group()]
        stem=quote[:match.start()]+'___'+quote[match.end():]
        need(len(stem.replace('___','').strip())>=8,'Оставь в условии достаточно контекста.')
        if len(term.split())==1 and len(term)>=6:
            need(not any(w.startswith(norm(term)[:6]) for w in plain(stem.replace('___',' ')).split()),
                 'Ответ повторяется в другой форме в самом вопросе. Выбери другой термин.')
    else:
        stem=field('stem') if t<5 else ''
        if t==2:
            ans=[field('example')]
            crit=[re.sub(r'^(?:[ТTКK]\s*)?\d{1,2}\s*[:.)–—]\s*','',field('criterion'+str(k)),flags=re.I) for k in range(1,4)]
            distinct(crit,'Критерии Т2')
            need(not re.search(r'\b(?:какие|назовите|перечислите|укажите)\s+(?:основные\s+|все\s+)?(?:этапы|шаги)\b',norm(stem)),
                 'Задай вопрос о применении правила в ситуации, а не перечислении этапов.')
        elif t==3:ans=[field('truth')]
        else:
            if t==4:
                stem=re.sub(r'^кто из (?:перечисленных |указанных )?ролей\s+', 'Кто ', stem,flags=re.I)
            if t==4:opts=[field('correct'),field('wrong1'),field('wrong2')];good=[0]
            if t==5:
                stem='Какие утверждения соответствуют учебному материалу?'
                opts=[field(k) for k in ('correct1','correct2','wrong1','wrong2')];good=[0,1]
            if t==6:
                stem='Установите соответствие между элементами и их описаниями.'
                left=[field('left'+str(k)) for k in range(1,4)]
                opts=[field('right'+str(k)) for k in range(1,4)];good=[0,1,2]
            if t==7:
                stem='Расположите этапы в хронологическом порядке.' if kind=='хронология' else 'Расположите действия в порядке выполнения.'
                opts=[field('step'+str(k)) for k in range(1,4)];good=[0,1,2]
            distinct(opts, {4:'Варианты ответа',5:'Варианты ответа',6:'Правые элементы',7:'Действия'}[t])
            distinct(left,'Левые элементы')
            need(not any(re.match(r'^\s*(?:\d+|[A-Za-zА-Яа-я])[.)]\s',x) for x in opts+left),'Убери нумерацию из вариантов.')
            order=list(range(len(opts)))
            random.Random(digest((stem+quote).encode())).shuffle(order)
            if t in (6,7) and order==[0,1,2]:order=[2,0,1]
            ans=[str(order.index(v)+1) for v in good]
            if t==5:ans.sort(key=int)
            opts=[opts[k] for k in order]
    q=dict(t=t,topic=topic,options=opts,left=left,criteria=crit,stem=stem,answer=ans,why=field('why'),quote=quote,skill=SKILL[t-1])
    q['evidence']=list(parts)
    q['kind']=kind
    if kind=='хронология':
        q['skill']='Установить хронологию'
        need(not any(re.search(r'\b(?:перв\w*|втор\w*|трет\w*|затем|предыстория|следующ\w*|(?:1[5-9]|20)\d{2})\b',norm(o)) for o in opts),
             'Т7. Удали даты и номера этапов из вариантов.')
    return assess(validate(q,text),text)

def check_multiple(llm, q, source):
    # A separate blind decision for each option removes any dependence on option IDs.
    outcomes=[]
    reasons=[]
    for statement in q['options']:
        reply=llm.ask('Оцени одно утверждение только по данному отрывку. Подтверждено — отрывок доказывает утверждение. Опровергнуто — источник сообщает противоположное. Неясно — данных недостаточно, условие неоднозначно или утверждение нельзя понять отдельно. В reason обоснуй одним кратким предложением.',
           {'источник':source,'условие':q['stem'],'утверждение':statement},
           form({'reason':{'type':'string'},'decision':enum(['Подтверждено','Опровергнуто','Неясно'])}))
        need(reply.get('decision') in ('Подтверждено','Опровергнуто','Неясно'),'Не удалось проверить одно из утверждений.')
        outcomes.append(reply['decision'])
        reasons.append(clean(reply.get('reason',''))[:150])
    actual={str(i) for i,result in enumerate(outcomes,1) if result=='Подтверждено'}
    unknown=[i for i,d in enumerate(outcomes) if d=='Неясно']
    wrong=sorted(int(i)-1 for i in actual.symmetric_difference(set(q['answer'])))
    if unknown or wrong:
        n=(unknown or wrong)[0]
        raise ValueError(f'Т5. «{q["options"][n][:96]}» — {outcomes[n]}. {reasons[n]} Замени спорное утверждение. Проверь диапазон источника.')

def check_rubric(llm, visible, solution, q):
    rubric={'correct':'эталон не подтверждён','coverage':'вопрос или ответ не охватывает все требования',
        'separate':'критерии дублируют друг друга','fact1':'не подтверждён критерий 1',
        'fact2':'не подтверждён критерий 2','fact3':'не подтверждён критерий 3'}
    request=('Проверь по источнику. correct=true, если эталон верен и по сути согласуется с самостоятельным решением. '
      'coverage=true, если вопрос требует все три части ответа и эталон их раскрывает. '
      'separate=true, если три критерия оценивают разные факты. '
      'Для каждого критерия fact1, fact2, fact3 укажи true только если он обоснован текстом, проверяем и содержится в эталоне. '
      'Допускай равнозначные формулировки. В reason коротко назови конкретную ошибку, при её отсутствии напиши «нет».')
    verdict=llm.ask(request,dict(visible,решение=solution,эталон=q['answer'][0],критерии=q['criteria']),
                form({**{code:{'type':'boolean'} for code in rubric},'reason':{'type':'string'}}))
    errors=[message for code,message in rubric.items() if verdict.get(code) is not True]
    if errors:raise ValueError('Т2. '+', '.join(errors)+' — '+clean(verdict.get('reason',''))[:170])

def independent(llm,q,source):
    """No original key, rationale, criteria, evidence labels or generation request."""
    t=q['t']
    parts=evidence(q,source) if 'evidence' in q else [q['quote']]
    if t==4:return quality.check_single_blind(llm,q,' '.join(parts))
    if t==6:return quality.check_pairs_blind(llm,q,parts)
    if t==5:return check_multiple(llm,q,q['quote'] if 'evidence' in q else source)
    visible={'источник':parts[0] if len(parts)==1 else parts,'задание':q['stem']}
    if q['left']:visible['слева']={str(i):s for i,s in enumerate(q['left'],1)}
    if q['options']:visible['варианты']={str(i):s for i,s in enumerate(q['options'],1)}
    ref=q['answer']
    idx=enum(str(i+1) for i in range(len(q['options'])))
    if t==1:question='Восстанови вместо ___ слово или фразу точно как в источнике. В answer укажи только пропущенный текст.'
    if t==2:question='Дай самостоятельный полный ответ в поле answer.'
    if t==3:question='Верно ли утверждение? В answer напиши Да или Нет. Если фраза соединяет два независимых утверждения или её нельзя доказать либо опровергнуть, valid=false.'
    if t==7:question='Укажи номера предложенных действий в порядке выполнения. Номер первого действия в step_1, второго в step_2, третьего в step_3. Проверь, что каждый вариант является самостоятельным действием. Условие, обстоятельство или результат вместо шага, отсутствие строгого порядка или недостаток действий требуют valid=false.'
    if t==7 and q.get('kind')=='хронология':
        question='Укажи номера предложенных этапов от самого раннего к самому позднему в step_1, step_2, step_3. Проверь хронологию по трём цитатам. Если порядок спорен или не задан, valid=false.'
    fields={}
    if t<3:fields['answer']={'type':'string'}
    if t==3:fields['answer']=enum(['Да','Нет'])
    if t==7:
        prefix='step_'
        fields={prefix+str(i):idx for i in range(1,4)}
    fields['valid']={'type':'boolean'}
    data=llm.ask('Реши задание только по источнику. '+question+' Укажи valid=true только если вопрос однозначен и все сведения для решения есть в источнике.',visible,form(fields))
    need(data['valid'] is True,'При повторном решении не хватило оснований. Сделай условие однозначным и проверь выбранные предложения.')
    if t==2:
        return check_rubric(llm,visible,text_field(data,'answer'),q)
    if t<5:actual=[text_field(data,'answer')]
    if t==7:actual=[str(data[prefix+str(k)]) for k in range(1,4)]
    need(list(map(norm,actual))==list(map(norm,ref)),'Повторное решение отличается от ключа. Выбери однозначный факт и проверь каждый ответ.')

def evidence(q,source):
    parts=q.get('evidence',[q['quote']])
    need(isinstance(parts,list) and 1<=len(parts)<=3 and q['quote']==parts[0],
         'Проверьте ссылку на материал.')
    need(all(isinstance(x,str) and 10<=len(x)<=500 and x in source for x in parts)
         and sum(map(len,parts))<=500,'Одна из цитат отсутствует в источнике.')
    return parts

def describe(q):
    return ' '.join([q['stem'],*q['left'],*q['options']])[:420]

def generate(llm,fragment,t,bank,topic,log,edit=None):
    text=fragment['text']
    bank=[q for q in bank if q['status']!='Источник изменён']
    related=[b for b in bank if b['t']==t and b['topic']==topic]
    passages=excerpts(text,t,bank,edit)
    if not passages:
        if t==7:return None,'Т7. В источнике нет трёх явно упорядоченных действий или этапов. Условия и перечни не считаются шагами.'
        return None,'Подходящей содержательной цитаты для этой формы нет.'
    error='';previous=None
    for attempt in range(1,4):
        kind,seq=passages[(attempt-1)%len(passages)]
        parts=[text[a:b] for a,b in seq]
        stage='создание'
        location=', '.join(f'{a+1}–{b}' for a,b in seq)
        log(f'Т{t}. Фрагмент, знаки {location} • всего {sum(map(len,parts))} • {kind}.')
        try:
            data={'материал':parts[0] if len(parts)==1 else parts,'тема':topic}
            if related:data['не повторять']=[describe(q) for q in related[-5:]]
            if edit:data['правка преподавателя']=edit
            if error and len(passages)==1:
                data['что исправить']=error
                if isinstance(previous,dict):
                    data['прошлая попытка']={k:v[:280] for k,v in previous.items() if isinstance(v,str) and k in RULE[t][0].split()}
            elif error:
                data['уточнение']='Выбран новый отрывок. Используй только его факты.'
            instruction=RULE[t][1]
            if kind=='хронология':
                instruction=('Каждая из трёх цитат описывает свой исторический этап. Выбери один общий признак для сравнения этапов. '
                    'В step1, step2, step3 укажи три коротких отличительных признака или три события в хронологическом порядке, по одному из каждой цитаты. '
                    'Не пиши номера этапов, даты, слова «первый», «второй», «затем». Если в источнике нет однозначной хронологии, possible=false.')
            prompt=('Составь задание «'+TYPES[t-1]+'». '+instruction+
                ' Все сведения для решения должны быть в поле «материал». Сформулируй самостоятельное задание без ссылки на отрывок. '
                'В why кратко объясни ответ по смыслу. Варианты пиши без букв и номеров. '
                'Укажи possible=true только при достаточных сведениях. Иначе possible=false и краткая причина в why.')
            response_form=make_form(t)
            if t==6 and kind=='определения':
                for i,part in enumerate(parts,1):
                    response_form['properties']['left'+str(i)]=enum([quality.definition(part)[0]])
            raw=llm.ask(prompt,data,response_form)
            previous=raw
            if raw.get('possible') is False:
                reason='Недостаточно оснований. '+clean(raw.get('why',''))[:180]
                if attempt>=len(passages):
                    log(f'Т{t}. Попытка {attempt}, {stage}. {reason}')
                    return None,reason
                raise ValueError(reason)
            need(raw['possible'] is True,'Не удалось определить применимость задания.')
            stage='форма и цитата'
            q=build(raw,t,text,parts,topic,kind)
            q['positions']=location
            check_overlap(q,bank)
            need(not any(similar(q,b) for b in bank),'Вопрос повторяется, выбери другой факт.')
            stage='решение без ключа'
            independent(llm,q,text)
            peers=[describe(x) for x in related[-6:] if not edit or x['stem']!=edit[0]]
            if peers:
                stage='поиск повторов'
                comp=llm.ask('Проверяет ли новый вопрос тот же факт с тем же ответом, что прежний? Одно совпадение темы недостаточно.',
                             {'новый':describe(q),'прежние':peers},schema(duplicate='boolean'))
                need(comp['duplicate'] is False,'Смысловой повтор, выбери иной факт.')
            q['review_version']='0.5'
            return q,''
        except (KeyError,ValueError,TypeError,AttributeError,IndexError) as e:
            error=('Ответ не завершён. Дай краткие формулировки и одно предложение обоснования.' if isinstance(e,json.JSONDecodeError) else str(e)[:350])
            log(f'Т{t}. Попытка {attempt}, {stage}. {error}')
    return None,error


class Engine05(core.Subject):
    def add(self,q,fid,index):
        parts=evidence(q,self.source(fid)['parts'][index]['text']) if 'evidence' in q else [q['quote']]
        result=super().add(q,fid,index)
        if getattr(self,'original_label',None):
            result['ref']=self.original_label+' / '+fid[:8]
        if q.get('positions'):result['ref']+=' / знаки '+q['positions']
        if len(parts)>1:
            result['ref']+='\nДополнительные цитаты\n'+'\n'.join('«'+x+'»' for x in parts[1:])
        return result

    def publish(self,p,final):
        # Recheck legacy and changed keys before both draft and final export.
        notes=[]
        for v,variant in enumerate(p['variants'],1):
            notes.extend(f'Вариант {v}. '+x for x in hints(variant))
            for n,q in enumerate(variant,1):
                source=self.source(q['fid'])['parts'][q['index']]['text']
                try:
                    validate(q,source)
                    if 'evidence' in q:evidence(q,source)
                    assess(q,source)
                    check_overlap(q,[self.get(prev['id']) for prev in variant[:n-1]])
                    if q['t'] in (4,5,6,7):
                        original=self.get(q['id'])
                        need(all(original.get(k)==q.get(k) for k in ('t','stem','left','quote','evidence','kind'))
                             and sorted(original['options'])==sorted(q['options'])
                             and quality.ordered(original)==quality.ordered(q),
                             'Содержание или ключ изменились после проверки. Соберите черновик заново.')
                        if original.get('review_version')!='0.5':
                            independent(self.llm,q,source)
                except ValueError as exc:
                    raise ValueError('Проверьте '+q['id']+' перед выпуском. '+str(exc)) from exc
        if notes and final:
            raise ValueError('Вопросы подсказывают ответы. '+notes[0]+' Замените задание в черновике.')
        result=super().publish(p,final)
        if notes:
            folder=Path(result.splitlines()[0])
            core.write(folder/'Подсказки.txt','Перед выпуском замените один вопрос каждой пары.\n'+'\n'.join(notes))
            result=result.splitlines()[0]+'\nПодсказки между заданиями. Откройте Подсказки.txt и замените один вопрос каждой пары.'
        return result

    def make(self,fid,n,t):
        self.checkpause()
        topic=self.source(fid)['parts'][n]['topic']
        self.progress(f'Т{t} • {TYPES[t-1]} • '+topic)
        print(f'Т{t} из 7. {TYPES[t-1]}…',flush=True)
        started=time.monotonic()
        q,reason=generate(self.llm,self.source(fid)['parts'][n],t,self.s['bank'],topic,self.log)
        if q:self.add(q,fid,n)
        result='добавлено '+q['id'] if q else reason
        self.log(f'Т{t}. {topic} • {round(time.monotonic()-started,1)} с • '+result)
        print('  '+result,flush=True)
        return q

def choose_lecture(root):
    paths=[]
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or folder.name.startswith(('_','.','~')) or folder.is_symlink() or folder.resolve().parent!=root.resolve():continue
        paths.extend(sorted(core.paths_in(folder)[0]))
    need(paths,'Создайте папку дисциплины внутри ИИ-агент и положите туда DOCX, PDF с текстом, PPTX, TXT или MD.')
    print('Выберите один учебный файл. Проба создаст отдельный банк в _Пилот и не изменит банк дисциплины.')
    for i,path in enumerate(paths,1):print(i,path.relative_to(root))
    n=input('Номер файла (Enter — отмена): ').strip()
    if not n:return None
    need(n.isdecimal() and 1<=int(n)<=len(paths),'Неверный номер файла.')
    path=paths[int(n)-1]
    need(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),'Путь к файлу изменился.')
    need(path.stat().st_size<=50*1024**2,'Файл превышает 50 МБ.')
    warnings=[]
    try:parts=list(core.fragments(path,warnings))
    except Exception as exc:raise ValueError('Не удалось прочитать файл. '+str(exc)[:160])
    for warning in warnings[:3]:print(warning)
    need(parts,'Нет читаемого текста. Добавьте расшифровку или текстовый документ.')
    print('Для начала выберите фрагмент с правилами, понятиями и порядком действий.')
    for i,(label,text) in enumerate(parts,1):print(f'{i}. {label} • {len(text)} знаков • {text[:80]}')
    n=input('Номер одного фрагмента (Enter — отмена): ').strip()
    if not n:return None
    need(n.isdecimal() and 1<=int(n)<=len(parts),'Неверный номер фрагмента.')
    label,body=parts[int(n)-1]
    return (str(path.relative_to(root))+' / '+label,body)

def last_sample(root):
    pilot=root/'_Пилот'
    need(not pilot.is_symlink() and pilot.resolve().parent==root.resolve(),'Недопустимый путь к папке пилота.')
    found=[]
    if pilot.is_dir():
        for directory in pilot.iterdir():
            match=re.fullmatch(r'Проверка(?:031|04|05)_(\d{8}-\d{6}-\d{6})',directory.name)
            if not match or directory.is_symlink() or not directory.is_dir() or directory.resolve().parent!=pilot.resolve():continue
            label=directory/'_Источник.info'
            body=directory/'Фрагмент.txt'
            if not all(x.is_file() and not x.is_symlink() and x.resolve().parent==directory.resolve()
                       and 1<=x.stat().st_size<=20000 for x in (label,body)):continue
            found.append((match[1],label,body))
    need(found,'Сохранённая проба лекции не найдена. Выберите пункт 5, затем файл и фрагмент.')
    _,label,body=max(found,key=lambda entry:entry[0])
    result=tuple(x.read_text(encoding='utf-8-sig').strip() for x in (label,body))
    need(all(result) and len(result[0])<=1200 and len(result[1])<=3250 and
         all(len(x.splitlines())==1 for x in result),'Формат сохранённой пробы изменился. Выберите пункт 5.')
    print('Повтор по сохранённой копии. Для обработки изменений в лекции используйте пункт 5.')
    return result

def trial(root,llm,sample=None):
    pilot=root/'_Пилот'
    need(not pilot.is_symlink() and pilot.resolve().parent==root.resolve(),'Недопустимый путь к папке пилота.')
    path=pilot/('Проверка05_'+core.now())
    path.mkdir(parents=True)
    label,body=sample or ('Практикум из ТЗ',TEXT)
    core.write(path/('Фрагмент.txt' if sample else 'Практикум.txt'),body)
    if sample:core.write(path/'_Источник.info',label)
    print(label,flush=True)
    print('ИИ-Методист 0.5. Все семь типов проверяются заново. Предыдущие банки не загружаются.',flush=True)
    print('Результаты сохраняются в',path,flush=True)
    a=Engine05(path,llm)
    if sample:a.original_label=label
    start=time.monotonic()
    try:
        a.run(*core.paths_in(path))
        questions={q['t']:q for q in a.s['bank'] if q['status'] in core.OK}
        title='Типов заданий в банке — '+str(len(questions))+' из 7'
        info=['ИИ-Методист 0.5',title, f'{llm.name} • {llm.calls} запросов • {time.monotonic()-start:.1f} с',
              'Требуется проверка преподавателем. В этом отчёте есть ответы.']
        info.append('Новая проверка без переноса вопросов. Количество типов не заменяет оценку качества преподавателем.')
        if a.s['paused']:info.append('Обработка прервана. Проверьте доступность Ollama и запустите выбранную пробу снова.')
        notes=hints(list(questions.values()))
        info+=['','Возможные подсказки при объединении в один вариант']
        info+=notes or ['Явных совпадений не найдено. Проверьте смысловые подсказки вручную.']
        info+=['','Исходный текст',label,body]
        for t,name in enumerate(TYPES,1):
            info+=['',f'Т{t}  /  {name}']
            if t in questions:
                q=questions[t]
                info.append(q['id']+' • создано в этом запуске')
                info.extend(wording(q)+['Ответ — '+key(q)]+['1 балл — '+c for c in q['criteria']]+['Обоснование — '+q['why'],'Знаки в исходном фрагменте — '+q['positions']]+['Источник — '+z for z in q['evidence']])
            else:
                attempts=[x.split('  ',1)[-1] for x in a.s['log'] if f'  Т{t}. ' in x and ' • ' in x and ' с • ' in x]
                if attempts:info.append('Задание не принято. '+attempts[-1].split(' • ',2)[-1])
                elif a.s['paused']:info.append('Проверка этого типа не завершена.')
                else:info.append('Задание не принято. Подробности ниже в журнале.')
        info+=['','Журнал проверки',*a.s['log']]
        out=a.out/'Итог.txt'
        core.write(out,'\n'.join(info))
        conclusion='Проверка завершена.'
        if a.s['paused']:
            conclusion='Проверка прервана. После устранения причины выберите пункт '+('6' if sample else '1')+'.'
        elif len(questions)<7:
            conclusion='Проверка завершена. Причины пропусков указаны в журнале в конце отчёта.'
        print(title+'\n'+conclusion+'\nИтоговый файл — '+str(out),flush=True)
        return out
    finally:a.db.close()

MODES = {'trial': '1', 'watch': '2', 'command': '3'}

def choose_action():
    print('ИИ-МЕТОДИСТ  0.5')
    print('1. Новая проверка на практикуме')
    print('2. Наблюдать за папками дисциплин')
    print('3. Дать команду работающему агенту')
    print('4. Открыть последний результат проверки 0.5')
    print('5. Проба на одном фрагменте вашей лекции')
    print('6. Повторить последний сохранённый фрагмент лекции')
    print('0. Выйти')
    return input('Номер действия: ').strip()

def main(mode=None):
    code = choose_action() if mode is None else MODES[mode]
    if code=='0':return
    if code in ('1','5','6'):
        try:
            sample=choose_lecture(core.RUN) if code=='5' else last_sample(core.RUN) if code=='6' else None
            if code=='5' and not sample:return
            file=trial(core.RUN,Local(),sample)
        except (ValueError,OSError) as exc:sys.exit(str(exc))
        if os.name=='nt':os.startfile(file.parent)
        return
    if code=='3':
        import menu
        return
    if code=='4':
        files=sorted((core.RUN/'_Пилот').glob('Проверка05_*/_Результаты/Итог.txt'))
        if not files:sys.exit('Пока нет завершённой проверки 0.5. Выберите пункт 1, 5 или 6.')
        print(files[-1])
        if os.name=='nt':os.startfile(files[-1].parent)
        return
    if code!='2':sys.exit('Выберите пункт меню от 0 до 6.')
    lock=sqlite3.connect(core.HERE/'watch.lock.sqlite',timeout=1)
    try:
        try:lock.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError:sys.exit('Наблюдение уже запущено. Для отправки команды откройте 05_Команда.cmd.')
        core.Subject=Engine05
        core.generate=generate
        print('ИИ-Методист 0.5. Для остановки нажмите Ctrl+C.')
        try:core.watch(core.RUN)
        except KeyboardInterrupt:print('Наблюдение остановлено.')
    finally:lock.close()

if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description='ИИ-Методист 0.5. Без аргументов открывается меню.')
    parser.add_argument('mode', nargs='?', choices=MODES,
                        help='trial — практикум, watch — наблюдение, command — команда')
    main(parser.parse_args().mode)
