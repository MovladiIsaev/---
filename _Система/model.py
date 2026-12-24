"""One local model. The only model transport is loopback, without proxies or redirects."""
import re, json, http.client, hashlib, os
from pathlib import Path
from difflib import SequenceMatcher
from collections import Counter

HERE=Path(__file__).resolve().parent
TYPES=['Дополнение','Свободное изложение','Да или нет','Один ответ','Несколько ответов','Соответствие','Последовательность']
POINTS=[1,3,1,1,2,2,2]
LEVELS=['Базовый','Повышенный','Базовый','Базовый','Средний','Средний','Средний']
LETTERS='АБВГДЕЖЗ'
RULES=[
'В тексте ровно один пропуск ___ . Короткий однозначный ответ. options и left пусты. answer содержит один эталон.',
'Свободное изложение. В answer один пример полного ответа. В criteria три отдельных проверяемых критерия по одному баллу. options и left пусты.',
'Одно утверждение, на которое ответить да или нет. options и left пусты, answer содержит только Да либо Нет. При Нет объясни верное утверждение.',
'Один верный ответ из 3–6. options содержит варианты без букв. answer содержит номер верного варианта от 1 строкой. left пуст.',
'Несколько верных ответов из 4–8. Есть хотя бы один неверный и два верных. В answer номера верных вариантов от 1 строками. left пуст.',
'Соотнесение. left и options содержат от 3 до 6 элементов, поровну. Правые варианты перемешай. В answer для каждого левого по порядку укажи номер соответствующего правого от 1 строкой. Все номера различны.',
'Порядок действий, однозначно заданный источником. options содержит 3–7 перемешанных шагов. В answer их номера от 1 строками в верном порядке. left пуст.']
def dump(x): return json.dumps(x,ensure_ascii=False)
def digest(b): return hashlib.sha256(b).hexdigest()
def norm(t): return ' '.join(t.lower().replace('ё','е').split())
def clean(t): return re.sub(r'[\x00-\x1f]+',' ',t).strip()
def need(ok,msg):
    if not ok: raise ValueError(msg)
def schema(**fields):
    return {'type':'object','properties':{k:({'type':'array','items':{'type':'string'}} if v=='list' else {'type':v}) for k,v in fields.items()},'required':list(fields),'additionalProperties':False}

class Offline(Exception):pass
class Limit(Exception):pass

class Local:
    def __init__(self):
        self.name='qwen3:4b'
        self.limit=120
        self.calls=0
        self.system=(HERE/'Инструкция.txt').read_text(encoding='utf-8-sig')
    def ask(self,task,data,form):
        if self.calls>=self.limit:raise Limit('Предел запросов. Продолжение по команде «Продолжить».')
        self.calls+=1
        payload={'model':self.name,'stream':False,'think':False,'format':form,'options':{'temperature':0.15,'num_ctx':8192,'num_predict':1800},
            'messages':[{'role':'system','content':self.system+'\n'+task},{'role':'user','content':dump(data)}]}
        conn=http.client.HTTPConnection('127.0.0.1',11434,timeout=300)
        try:
            conn.request('POST','/api/chat',dump(payload).encode(),{'Content-Type':'application/json'})
            response=conn.getresponse()
            body=response.read()
            if response.status!=200:raise Offline('Ollama вернула код '+str(response.status)+'. Проверьте модель qwen3:4b.')
            return json.loads(json.loads(body)['message']['content'])
        except (OSError,http.client.HTTPException,KeyError) as e:
            raise Offline('Нет ответа локальной модели. Запустите Ollama и проверьте qwen3:4b.') from e
        finally:conn.close()

def validate(q,source):
    t=q['t']; a=q['answer']; o=q['options']; l=q['left']; c=q['criteria']
    need(t in range(1,8),'неизвестный тип')
    for s in [q['stem'],q['quote'],q['why'],q['skill'],*o,*l,*a,*c]:
        need(isinstance(s,str) and 0<len(s.strip())<=700 and clean(s)==s,'пустое или слишком длинное поле')
    need(8<=len(q['stem'])<=440,'длина вопроса')
    need(10<=len(q['quote'])<=500 and norm(q['quote']) in norm(source),'нет точной цитаты')
    need(len(a)>0 and len(set(map(norm,a)))==len(a),'повтор ключа')
    for x in [o,l,c]:need(len(x)==len(set(map(norm,x))) and all(len(s)<=200 for s in x),'повтор или длина элементов')
    need((t==2 and len(c)==3) or (t!=2 and not c),'критерии Т2')
    if t<4:need(not o and not l and len(a)==1,'открытый ответ')
    if t==1:need(q['stem'].count('___')==1 and len(a[0])<130,'пропуск')
    if t==3:need(norm(a[0]) in ('да','нет'),'ожидалось да/нет')
    if t>=4:
        need(all(x in [str(i+1) for i in range(len(o))] for x in a),'несуществующий вариант')
        if t!=6:need(not l,'лишние пары')
        if t==4:need(3<=len(o)<=6 and len(a)==1,'один верный')
        if t==5:need(4<=len(o)<=8 and 2<=len(a)<len(o),'множество верных')
        if t==6:need(3<=len(o)==len(a)==len(l)<=6,'ошибка пар')
        if t==7:need(3<=len(o)==len(a)<=7,'ошибка порядка')
    return q

def similar(a,b):
    if a['t']!=b['t']:return False
    def key(q):
        return norm(q['stem']+' '+' '.join(sorted(q['options']+q['left'])))
    x,y=key(a),key(b)
    if x==y:return True
    if re.findall(r'\d+',x)!=re.findall(r'\d+',y):return False
    return SequenceMatcher(None,x,y).ratio()>.94

def generate(llm,fragment,t,bank,topic,log,edit=None):
    """Plan a candidate, solve without its key, retry with the exact error, then defer."""
    text=fragment['text']
    bank=[q for q in bank if q['status']!='Источник изменён']
    related=[b for b in bank if b['t']==t and b['topic']==topic]
    avoid=[q['stem'][:140] for q in related[-10:]]
    error=''
    for attempt in range(3):
        try:
            q=llm.ask('Составь одно задание. '+RULES[t-1]+' Поля stem — задание без нумерации, skill — умение, quote — короткая дословная цитата из текста, why — обоснование. criteria пуст кроме Т2. Укажи possible=true для готового вопроса. Если материала не хватает, верни possible=false и пустые поля. Не повторяй прежние вопросы.',
                {'правка преподавателя':edit,'материал':text,'тема':topic,'не повторять':avoid,'исправь':error},
                schema(possible='boolean',stem='string',options='list',left='list',answer='list',criteria='list',quote='string',why='string',skill='string'))
            if not q['possible']:return None,'недостаточно оснований'
            q.update(t=t,topic=topic)
            validate(q,text)
            need(not any(similar(q,b) for b in bank),'вопрос повторяется')
            test={k:q[k] for k in ('stem','left','options')}
            solved=llm.ask('Реши задание только по источнику. '+RULES[t-1]+' Верни answer и valid=true при однозначном решении. Верни valid=false при неоднозначности или нехватке данных. Не смотри на предполагаемый ответ. Для Т2 реши самостоятельно.',
                {'задание':test,'материал':text},schema(valid='boolean',answer='list'))
            need(solved['valid'],'вопрос неоднозначен')
            a,b=[[norm(s) for s in x] for x in [solved['answer'],q['answer']]]
            if t==2:
                verdict=llm.ask('Все три критерия и эталон обоснованы источником, согласуются с решением и отвечают вопросу? Оцени содержание, не дословность.',
                    {'источник':text,'вопрос':test,'решение':a,'эталон':b,'критерии':q['criteria']},schema(valid='boolean'))
                need(verdict['valid'],'не подтверждены критерии')
            else:need((sorted(a)==sorted(b) if t==5 else a==b),'повторное решение отличается')
            if related:
                peers=[x['stem'] for x in related[-6:] if not edit or x['stem']!=edit[0]]
                if peers:
                    comp=llm.ask('Сравни вопрос с прежними. Повтором считать тот же самый проверяемый факт с тем же ответом, в том числе перефразированный. Не считай повтором одно лишь совпадение темы.',{'новый':q['stem'],'прежние':peers},schema(duplicate='boolean'))
                    need(not comp['duplicate'],'смысловой повтор')
            return q,''
        except (KeyError,ValueError,TypeError,AttributeError,IndexError) as e:
            error=str(e)[:110];log('Т%d. Попытка %d. %s'%(t,attempt+1,error))
    return None,error
