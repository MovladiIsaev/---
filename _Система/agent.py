"""ИИ-Методист. Общие операции с дисциплинами, банками и резервными копиями."""
from documents import *
import sqlite3, sys, shutil, time, datetime, tempfile, contextlib, itertools, zipfile, traceback
from copy import deepcopy

OK={'Проверено агентом','Утверждено','Учебный пример'}
EXT={'.md','.txt','.docx','.pptx','.pdf'}
RUN=HERE.parent
def now():return datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
def write(path,s):
    tmp=path.with_name('~'+path.name);tmp.write_text(s,encoding='utf-8-sig');tmp.replace(path)
def empty():
    return dict(files={},bank=[],tasks=[],plans={},versions=[],rev=0,log=[],paused=False,done=[],topics=[],pending=None)

class Subject:
    def __init__(self,folder,llm):
        self.folder=folder.resolve();self.out=folder/'_Результаты'
        need(not self.out.is_symlink() and self.out.resolve().is_relative_to(self.folder),'Ссылка на внешнюю папку')
        self.out.mkdir(exist_ok=True)
        for p in self.out.rglob('*'):
            need(not p.is_symlink() and p.resolve().is_relative_to(self.out.resolve()),'Недопустимая ссылка в результатах')
        self.llm=llm
        self.db=sqlite3.connect(self.out/'Память.sqlite3')
        self.db.execute('CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, body TEXT)')
        data=self.db.execute('SELECT body FROM state WHERE id=1').fetchone()
        self.s=json.loads(data[0]) if data else empty()
    def save(self):
        with self.db:self.db.execute('REPLACE INTO state VALUES(1,?)',(dump(self.s),))
    def log(self,line):
        self.s['log']=(self.s['log']+[now()[:15]+'  '+line])[-150:]
        self.save()
    def info(self):
        active=[q for q in self.s['bank'] if q['status'] in OK]
        lines=[self.folder.name,'Допущено в черновики: '+str(len(active)),'Всего в банке: '+str(len(self.s['bank']))]
        for i,k in enumerate(TYPES,1):lines.append(f'Т{i}. {k}: '+str(sum(q['t']==i for q in active)))
        lines+=['','Темы']+[f'{n}. {x}' for n,x in enumerate(self.s['topics'],1)]
        lines+=['','Задач в очереди: '+str(len(self.s['tasks']))]
        for p in self.s['plans'].values():lines.append(f"РА-{p['ra']}, ред. {p['rev']}. "+('Выпущено' if p.get('final') else 'Черновик'))
        if self.s.get('pending'):lines.append('Ожидает материалов: '+self.s['pending'])
        if self.s['paused']:lines.append('Пауза. Для возобновления напишите «Продолжить».')
        if self.s.get('demo'):lines.append('Демонстрационные вопросы подготовлены заранее. Вызовов модели нет.')
        return '\n'.join(lines)
    def report(self,result=''):
        self.save()
        try:bankfile(self.s,self.out)
        except PermissionError:result+='\nЗакройте Банк.xlsx и запросите отчёт повторно.'
        history='\n'.join(self.s['log'])
        for f in self.s['files'].values():
            if f['active']:
                for g in f['parts']:
                    if g.get('dispute'):history+='\nСпорный фрагмент: '+g['dispute']
        write(self.out/'Журнал.txt',history)
        msg=(result+'\n\n'+self.info()+'\n\nПоследние события\n'+'\n'.join(self.s['log'][-35:])).strip()
        write(self.out/'Отчёт.txt',msg)
        self.progress(result or 'Банк обновлён')
        print(self.folder.name, result or 'Банк обновлён',flush=True)
    def progress(self,label):
        try:
            write(self.out/'Ход работы.txt',datetime.datetime.now().strftime('%H:%M:%S')+'  '+label+'\nБанк: '+str(len(self.s['bank']))+' записей. Запросов к модели за текущий проход: '+str(self.llm.calls)+'\n')
        except OSError:pass
    def checkpause(self):
        path=self.folder/'Команда.txt'
        if path.is_file() and not path.is_symlink() and path.stat().st_size<256:
            try:pause=norm(path.read_text(encoding='utf-8-sig'))=='пауза'
            except (OSError,UnicodeError):pause=False
            if pause:raise Limit('Пауза по команде преподавателя.')
    def resume_tasks(self):
        try:
            self.process()
            if self.s.get('pending'):
                return self.command(self.s['pending'])
        except (Limit,Offline):
            self.s['paused']=True;self.save()
            raise
        return 'Очередь обработана.'
    def source(self,fid):return self.s['files'][fid]
    def add(self,q,fid,index):
        file=self.source(fid);part=file['parts'][index]
        validate(q,part['text'])
        need(not any(similar(q,b) for b in self.s['bank'] if b['status']!='Источник изменён'),'Повтор')
        q.update(id='Q%05d'%(len(self.s['bank'])+1),ref=file['path']+' / '+part['label']+' / '+fid[:8],fid=fid,index=index,
                 level=LEVELS[q['t']-1],points=POINTS[q['t']-1],status='Учебный пример' if self.s.get('demo') else 'Проверено агентом',used=[])
        if q['topic'] not in self.s['topics']:self.s['topics'].append(q['topic'])
        self.s['bank'].append(q)
        return q
    def scan(self,paths):
        current={};errors=[];changed=False;unreadable=set()
        for path in sorted(paths):
            name=str(path.relative_to(self.folder))
            try:
                size=path.stat().st_size
                need(size<=50*1024**2,'более 50 МБ')
                need(len(current)<30 and sum(x[1] for x in current.values())+size<=300*1024**2,'лимит дисциплины')
                fid=digest(path.read_bytes())
                if fid in current:continue
                current[fid]=(name,size)
                f=self.s['files'].get(fid)
                if f and f['active']:
                    if f['path']!=name:
                        changed=True;f['path']=name
                        for q in self.s['bank']:
                            if q['fid']==fid:q['ref']=name+' / '+f['parts'][q['index']]['label']+' / '+fid[:8]
                    continue
                groups=[dict(label=k,text=v) for k,v in fragments(path,errors)]
                need(groups,'нет текста')
                previous=next(((k,entry) for k,entry in self.s['files'].items()
                               if entry['active'] and entry['path']==name and k!=fid and k not in current),None)
                self.s['files'][fid]=dict(path=name,parts=groups,active=True)
                for n,g in enumerate(groups):
                    if previous:
                        oldid,old=previous
                        j=next((i for i,x in enumerate(old['parts']) if x['text']==g['text'] and 'summary' in x and not x.get('dispute')),None)
                        if j is not None and not any(task[:2]==[oldid,j] for task in self.s['tasks']):
                            g.update({k:old['parts'][j][k] for k in ('summary','topic','dispute')})
                            for q in self.s['bank']:
                                if q['fid']==oldid and q['index']==j:
                                    q.update(fid=fid,index=n,ref=name+' / '+g['label']+' / '+fid[:8])
                            continue
                    self.s['tasks'].append([fid,n,0])
                self.log('Новый источник '+name+' • '+str(len(groups))+' фрагм.')
                changed=True
            except Exception as e:
                if isinstance(e,OSError):unreadable.add(name)
                errors.append(name+' — '+str(e)[:140]+'. Проверьте доступ или добавьте текстовую расшифровку.')
        for fid,f in self.s['files'].items():
            if f['active'] and fid not in current and f['path'] not in unreadable:
                changed=True;f['active']=False
                for q in self.s['bank']:
                    if q['fid']==fid and q['status'] not in ('Отклонено','Прошлая редакция'):q['status']='Источник изменён'
                self.s['tasks']=[t for t in self.s['tasks'] if t[0]!=fid]
                self.log('Проверить связанные задания: '+f['path'])
        for err in errors:self.log(err)
        self.save()
        return changed or bool(errors)
    def analyse(self,fid,n):
        g=self.source(fid)['parts'][n]
        other=[{'тема':p['topic'],'тезис':p['summary']} for f in self.s['files'].values() if f['active'] for p in f['parts'] if 'summary' in p and not p.get('dispute')]
        data=self.llm.ask('Изучи фрагмент. Выбери короткое название темы, по возможности существующее. Дай краткое изложение учебных фактов. В conflict укажи только прямое противоречие прежним тезисам с обеими формулировками. Иначе пустая строка.',
            {'текст':g['text'],'предыдущие':other[-10:]},schema(topic='string',summary='string',conflict='string'))
        topic=clean(data['topic'])[:100]
        need(topic,'пустая тема')
        g.update(topic=topic,summary=clean(data['summary'])[:450],dispute=clean(data['conflict'])[:500])
        if g['dispute'].lower() in ('нет','нет.','отсутствует','none','null'):g['dispute']=''
        if g['dispute']:
            self.log('Расхождение '+fid[:8]+'-'+str(n+1)+': '+g['dispute'])
            for q in self.s['bank']:
                if q['topic']==topic and q['status'] in OK:q['status']='На проверке'
        elif topic not in self.s['topics']:self.s['topics'].append(topic)
    def make(self,fid,n,t):
        g=self.source(fid)['parts'][n]
        self.checkpause()
        self.progress(f'Подготовка Т{t}. '+g['topic'])
        q,err=generate(self.llm,g,t,self.s['bank'],g['topic'],self.log)
        if q:
            self.add(q,fid,n)
            self.log('Т%d. Добавлено %s, %s'%(t,q['id'],q['topic']))
            return q
        self.log('Т%d. %s / %s — %s. Добавьте материал по теме «%s».'%(t,self.source(fid)['path'],g['label'],err,g['topic']))
    def process(self):
        while self.s['tasks'] and not self.s['paused']:
            self.checkpause()
            fid,n,t=self.s['tasks'][0]
            self.progress('Анализ: '+self.source(fid)['path']+' / '+str(n+1))
            g=self.source(fid)['parts'][n]
            try:
                if t==0:
                    self.analyse(fid,n)
                    if g.get('dispute'):t=7
                else:self.make(fid,n,t)
            except (KeyError,ValueError,TypeError) as e:
                self.log('Проверьте фрагмент '+g['label']+' — '+str(e)[:100])
                if t==0:t=7
            if t==7:
                self.s['tasks'].pop(0)
                try:bankfile(self.s,self.out)
                except PermissionError:pass
            else:self.s['tasks'][0]=[fid,n,t+1]
            self.save()
    def get(self,id):
        q=next((x for x in self.s['bank'] if x['id']==id),None)
        need(q,'Нет задания '+id)
        return q
    def usable(self,q):
        if q['status'] not in OK:return False
        f=self.source(q['fid'])
        if not f['active']:return False
        if self.s.get('demo'):return True
        path=(self.folder/f['path']).resolve()
        return path.is_relative_to(self.folder) and path.is_file() and digest(path.read_bytes())==q['fid']
    def fill(self,t,topic,count,exclude):
        def available():
            return [q for q in self.s['bank'] if q['t']==t and q['topic']==topic and q['id'] not in exclude and q['status'] in OK]
        cand=available()
        if len(cand)<count and not self.s.get('demo'):
            for fid,f in self.s['files'].items():
                if not f['active']:continue
                for i,g in enumerate(f['parts']):
                    if g.get('topic')!=topic or g.get('dispute'):continue
                    while len(cand)<count:
                        q=self.make(fid,i,t)
                        if not q:break
                        cand.append(q)
        return sorted(cand,key=lambda q:(not q.get('lock'),len(q['used']),q['id']))
    def assemble(self,ra,v,n,topics,retake,cmd,term='Семестр 1',counts=None):
        need(4<=v<=10 and 7<=n<=100,'Нужно 4–10 вариантов и 7–100 вопросов.')
        fixed=self.s.get('pending_slots') if cmd==self.s.get('pending') else None
        if not retake and not fixed:
            need(topics and len(topics)<=n,'Укажите номера тем из отчёта, например «темы 1–3». Вопросов должно хватать на все выбранные темы.')
        prev=self.s['plans'].get(ra)
        if retake:
            need(prev and prev.get('final'),'Сначала утвердите исходную работу.')
            slots=prev['slots'];v=len(prev['variants']);term=prev['term']
        elif fixed:slots=fixed
        else:
            if counts:
                need(len(counts)==7 and min(counts)>0 and sum(counts)==n,'Нужно семь положительных квот, в сумме равных числу вопросов.')
                types=[i+1 for i,c in enumerate(counts) for _ in range(c)]
            else:types=[i%7+1 for i in range(n)]
            slots=[];usage=Counter()
            for i,t in enumerate(types):
                todo=[x for x in topics if not usage[x]]
                choices=todo if len(todo)==n-i else topics
                def score(x):
                    have=sum(q['topic']==x and q['t']==t and q['status'] in OK for q in self.s['bank'])
                    return (have-v*slots.count([t,x])>=v,-usage[x],have-v*slots.count([t,x]))
                topic=max(choices,key=score);usage[topic]+=1;slots.append([t,topic])
        self.s['pending']=cmd;self.s['pending_slots']=slots;self.save()
        exclude={q['id'] for q in self.s['bank'] if retake and q['used']}
        vs=[[] for _ in range(v)];missing=[]
        rng=random.Random(self.s['rev']+73)
        for i,(t,x) in enumerate(slots):
            pool=self.fill(t,x,v,exclude)
            if len(pool)<v:
                missing.append(f'{i+1}. {x}, Т{t}: не хватает {v-len(pool)}')
            for variant,q in zip(vs,pool):
                exclude.add(q['id']);variant.append(shuffle(q,rng))
        if missing:
            self.s['pending']=cmd;self.save()
            return 'Комплект пока не собран. Добавьте материал.\n'+'\n'.join(missing)
        self.s['pending']=None;self.s['pending_slots']=None
        plan=dict(ra=ra,term=term,slots=slots,variants=vs)
        return self.publish(plan,False)
    def publish(self,p,final):
        # A completed release cannot be altered by later source changes.
        if not final:p['rev']=self.s['rev']+1
        rev=p['rev'];ra=p['ra'];p['final']=final
        name=f'РА-{ra}_ред-{rev}'
        tag='Выпуски' if final else 'Черновики'
        dest=self.out/tag/name
        need(not dest.exists(),'Редакция уже записана. Проверьте архив.')
        seen=set();verified=set()
        for v in p['variants']:
            need(len(v)==len(p['slots']),'Не хватает позиций')
            for pos,q in zip(p['slots'],v):
                orig=self.get(q['id'])
                need(orig['status'] in OK and [q['t'],q['topic']]==pos,'Позиция потеряла допуск. Замените '+q['id'])
                need(q['id'] not in seen,'Повтор вопроса');seen.add(q['id'])
                if q['fid'] not in verified:
                    need(self.usable(orig),'Изменился исходник. Обновите банк.');verified.add(q['fid'])
                validate(q,self.source(q['fid'])['parts'][q['index']]['text'])
                q['ref']=orig['ref']
        if final:self.backup()
        self.progress('Сверка и запись документов '+name)
        dest.parent.mkdir(exist_ok=True)
        temp=Path(tempfile.mkdtemp(dir=self.out,prefix='_tmp'))
        try:
            export(temp,self.folder.name,p,final,self.s.get('demo',False))
            temp.rename(dest)
        finally:
            if temp.exists():shutil.rmtree(temp)
        if final:
            for id in seen:
                q=self.get(id);q['used'].append(name);q['status']='Утверждено'
        self.s['rev']=max(rev,self.s['rev'])
        self.s['plans'][ra]=p;self.s['versions'].append(deepcopy(p))
        self.log(tag+' / '+name)
        if final:
            try:self.backup()
            except OSError as e:self.log('Выпуск сохранён. Повторите команду «Резерв». '+str(e))
        return str(dest)+('' if final else f'\nПосле проверки: Утверждаю РА-{ra}, редакция {rev}')
    def backup(self):
        self.save();dest=self.out/'Резерв';dest.mkdir(exist_ok=True)
        target=dest/(now()+'.zip')
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('state.json',dump(self.s))
            z.write(Path(__file__).with_name('Инструкция.txt'),'Инструкция.txt')
            for path in (self.out/'Выпуски').rglob('*'):
                if path.is_file():z.write(path,path.relative_to(self.out))
        return str(target)
    def command(self,text):
        s=self.s
        raw=norm(text)
        for word,num in zip('один два три четыре пять шесть семь восемь девять десять'.split(),range(1,11)):
            raw=re.sub(r'\b'+word+r'\b',str(num),raw)
        def number(expr,default=None):
            m=re.search(expr,raw)
            return int(m[1]) if m else default
        ra=number(r'\bра[\s-]*([12])\b')
        if re.search(r'\bра[\s-]*\d+',raw) and ra is None:raise ValueError('Допустимы только РА-1 или РА-2.')
        if ra is None and len(s['plans'])==1:ra=int(next(iter(s['plans'])))
        ra=str(ra) if ra else ''
        plan=s['plans'].get(ra)
        if raw.startswith('проверить папки'):return 'Сверка файлов выполнена.'
        if raw.startswith(('покажи','отчет','статус','банк')):return 'Сводка и банк обновлены.'
        if raw.startswith('пауза'):s['paused']=True;return 'Обработка приостановлена.'
        if raw.startswith('продолж'):
            s['paused']=False;self.llm.calls=0;return self.resume_tasks()
        if raw.startswith('резерв'):return self.backup()
        if raw.startswith('повтори экспорт'):
            need(plan and plan['final'],'Выберите выпущенную РА.')
            dest=self.out/'Копии'/now()
            export(dest,self.folder.name,plan,True,s.get('demo',False))
            return str(dest)
        if raw.startswith('отмени план'):
            s['pending']=None;s['pending_slots']=None
            return 'Ожидающий план снят.'
        if raw.startswith('прими источник'):
            hit=re.search(r'([a-f0-9]{8})-(\d+)',raw)
            need(hit,'Укажите код из отчёта')
            fid=next((k for k in s['files'] if k.startswith(hit[1])),None)
            need(fid and self.source(fid)['active'],'Источник недоступен')
            n=int(hit[2])-1;parts=self.source(fid)['parts']
            need(0<=n<len(parts) and parts[n].get('dispute'),'Проверьте номер фрагмента')
            parts[n]['dispute']='';s['tasks'].append([fid,n,1])
            return 'Фрагмент разрешён для анализа.'
        if raw.startswith('утверждаю'):
            need(not s['pending'],'Есть незавершённый план. Сначала выполните «Отмени план» либо пополните банк.')
            rev=number(r'ред(?:акция|акцию|\.)?\s*(\d+)')
            need(plan and rev==plan['rev'] and re.search(r'\bра[\s-]*[12]\b',raw),'Укажите РА и актуальную редакцию из отчёта.')
            if plan['final']:return 'Уже выпущено. См. папку «Выпуски».'
            return self.publish(deepcopy(plan),True)
        if raw.startswith(('отклони','закрепи','открепи','разреши')):
            id=re.search(r'[qQ]\d+',raw)
            need(id,'Укажите номер Q00001')
            q=self.get(id[0].upper())
            if raw.startswith('отклони'):q['status']='Отклонено'
            elif raw.startswith('разреши'):
                need(q['status']=='На проверке' and self.source(q['fid'])['active'],'Недоступно')
                q['status']='Проверено агентом'
            else:q['lock']=raw.startswith('закрепи')
            self.log('Решение преподавателя: '+raw[:70]);return q['id']+' — обновлено.'
        if raw.startswith('исправь'):
            m=re.match(r'исправь\s+(Q\d+)\s*[:—-]\s*(.+)',text.strip(),re.I)
            need(m,'Формат: Исправь Q00001: пожелание')
            old=self.get(m[1].upper());need(self.usable(old),'Источник потерял допуск')
            need(not s.get('demo'),'В демо доступны замена и отклонение.')
            f=self.source(old['fid']);g=f['parts'][old['index']]
            q,err=generate(self.llm,g,old['t'],[x for x in s['bank'] if x!=old],old['topic'],self.log,edit=(old['stem'],m[2]))
            need(q,err)
            saved=old['status'];old['status']='Источник изменён'
            try:self.add(q,old['fid'],old['index'])
            except Exception:old['status']=saved;raise
            old['status']='Прошлая редакция';q['previous']=old['id']
            return 'Новая редакция '+q['id']+'. Проверьте её и соберите новый комплект.'
        if 'замени' in raw:
            v=number(r'вариант\w*\s*№?\s*(\d+)');i=number(r'вопрос\w*\s*№?\s*(\d+)')
            need(plan and v and i and 1<=v<=len(plan['variants']) and 1<=i<=len(plan['slots']),'Уточните РА, вариант и вопрос.')
            p=deepcopy(plan);old=p['variants'][v-1][i-1]
            need(not self.get(old['id']).get('lock'),'Сначала открепите вопрос.')
            taken={q['id'] for row in p['variants'] for q in row}
            pool=self.fill(old['t'],old['topic'],1,taken)
            need(pool,'Нет подходящей замены. Добавьте материал.')
            p['variants'][v-1][i-1]=shuffle(pool[0],random.Random(s['rev']))
            return self.publish(p,False)
        if raw.startswith(('собери','создай','подготовь','сформируй','пересдача')):
            need(ra,'Уточните РА-1 или РА-2.')
            active={g['topic'] for f in s['files'].values() if f['active'] for g in f['parts'] if g.get('topic') and not g.get('dispute')}
            active.update(q['topic'] for q in s['bank'] if q['status'] in OK)
            topics=[x for x in s['topics'] if x in active]
            topictext=re.sub(r',\s*(?=\d+\s*(?:вариант|вопрос|задан))','.',raw)
            tm=re.search(r'тем(?:ы|ам|а|е|у)?\s+([0-9 ,–-]+)',topictext)
            if tm:
                ids=[]
                for part in tm[1].strip(' ,').split(','):
                    nums=[int(x) for x in re.findall(r'\d+',part)]
                    need(nums and 1<=nums[0]<=nums[-1]<=len(s['topics']),'Неверные номера тем. См. отчёт.')
                    ids.extend(range(nums[0]-1,nums[-1]))
                topics=[s['topics'][i] for i in dict.fromkeys(ids)]
                need(all(x in active for x in topics),'Выбрана тема без действующего источника.')
            elif re.search(r'\bтем\w*\b',raw) and 'всем темам' not in raw and 'тому же плану' not in raw:raise ValueError('Укажите номера, например «темы 1–3».')
            quotas=re.search(r'квоты\s*([0-9, ]+)',raw)
            counts=[int(x) for x in re.findall(r'\d+',quotas[1])] if quotas else None
            v=number(r'(\d+)\s*вариант',4);n=number(r'(\d+)\s*(?:вопрос|задан)',sum(counts) if counts else 7)
            sem=number(r'семестр\s*(\d+)',1)
            need(1<=sem<=20,'Проверьте семестр')
            return self.assemble(ra,v,n,topics,'пересдач' in raw,text,'Семестр '+str(sem),counts)
        raise ValueError('Не понял команду. Пример: Собери РА-1, 4 варианта по 7 вопросов.')
    def run(self,paths,cmdpath):
        change=self.scan(paths);msg=''
        try:
            if cmdpath and cmdpath.is_file():
                arc=self.out/'Команды';arc.mkdir(exist_ok=True)
                name=now()+'.txt';cmdpath.rename(arc/name)
            arc=self.out/'Команды'
            queue=[p for p in sorted(arc.glob('*.txt')) if p.name not in self.s['done']]
            queue.sort(key=lambda path: not norm(path.read_text(encoding='utf-8-sig')).startswith(('продолж','пауза','покажи','отчет','статус')))
            for path in queue:
                if path.name in self.s['done']:continue
                command=path.read_text(encoding='utf-8-sig').strip()
                if norm(command)=='продолжить':
                    self.s['done'].append(path.name)
                    self.save()
                if self.s['paused'] and not norm(command).startswith(('продолж','пауза','покажи','отчет','статус','резерв')):
                    continue
                if norm(command).startswith(('собери','подготовь','создай','пересдача','сформируй','замени','в вариант')) and self.s['tasks'] and not self.s['paused']:
                    self.process()
                try:msg=self.command(command)
                except (Limit,Offline):
                    if self.s.get('pending')==command and path.name not in self.s['done']:self.s['done'].append(path.name)
                    raise
                except (ValueError,TypeError) as e:msg=str(e)
                if path.name not in self.s['done']:self.s['done'].append(path.name)
                self.log('Команда '+path.name+' — '+msg[:160])
            if not self.s['paused'] and self.s['tasks']:
                change=True;msg=self.resume_tasks()
            elif self.s['paused'] and queue and not msg:msg='Пауза. Сначала запишите команду «Продолжить».'
        except (PermissionError,ValueError) as e:
            msg='Проверьте параметры или закройте открытый файл: '+str(e)[:140]
            self.log(msg)
        except (Limit,Offline) as e:
            self.s['paused']=True;msg=str(e)+' Запишите команду «Продолжить».'
            self.log(msg)
        if change or msg:self.report(msg)

def paths_in(folder):
    paths=[];cmd=None
    def unavailable(e):raise e
    for root,dirs,files in os.walk(folder,followlinks=False,onerror=unavailable):
        root=Path(root)
        dirs[:]=[d for d in dirs if not d.startswith(('_','.','~')) and not (root/d).is_symlink() and (root/d).resolve().is_relative_to(folder)]
        for name in files:
            p=root/name
            if name.startswith(('.','~')) or p.is_symlink() or not p.resolve().is_relative_to(folder):continue
            if name.casefold()=='команда.txt':
                if root==folder:cmd=p
            elif p.suffix.lower() in EXT:paths.append(p)
    return paths,cmd

def signature(folder):
    paths,cmd=paths_in(folder)
    return sorted((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in paths+([cmd] if cmd else []))

def watch(root):
    root=root.resolve();states={};last={};clocks={}
    print('Наблюдаю за',root,flush=True)
    while True:
        try:items=list(root.iterdir())
        except OSError:
            time.sleep(5);continue
        misplaced=[f.name for f in items if f.is_file() and f.suffix.lower() in EXT and not f.name.startswith(('00_','_','~'))]
        if misplaced!=states.get('_root',[]):
            states['_root']=misplaced
            message='Переместите учебные материалы в папку дисциплины внутри «ИИ-агент». '+', '.join(misplaced) if misplaced else 'В корне нет учебных материалов.'
            print(message,flush=True)
            write(root/'_Подсказка.txt',message)
        for folder in items:
            if not folder.is_dir() or folder.name.startswith(('_','.')) or folder.is_symlink() or folder.resolve().parent!=root:continue
            a=None
            try:
                sig=signature(folder);t=time.monotonic()
                if states.get(folder)!=sig:
                    states[folder]=sig;clocks[folder]=t;last[folder]=0;continue
                if t-clocks[folder]<10 or (last.get(folder) and t-last[folder]<300):continue
                last[folder]=t
                paths,cmd=paths_in(folder)
                a=Subject(folder,Local())
                a.run(paths,cmd)
                if signature(folder)!=sig:last[folder]=0
            except Exception:
                with (HERE/'Ошибки.log').open('a',encoding='utf-8') as file:traceback.print_exc(file=file)
                print('Проверьте файлы в',folder.name,'и журнал _Система/Ошибки.log',flush=True)
            finally:
                if a:a.db.close()
        time.sleep(5)

def restore(archive):
    target=HERE/'Восстановлено'/now()
    target.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        state=json.loads(z.read('state.json'))
        state['paused']=True
        for item in z.namelist():
            dst=(target/item).resolve()
            need(dst.is_relative_to(target.resolve()),'Неверный путь')
            if item.startswith('Выпуски/') or item=='Инструкция.txt':
                dst.parent.mkdir(exist_ok=True,parents=True);dst.write_bytes(z.read(item))
        db=sqlite3.connect(target/'Память.sqlite3')
        db.execute('CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT)')
        db.execute('INSERT INTO state VALUES(1,?)',(dump(state),));db.commit();db.close()
        bankfile(state,target)
    return target

if __name__=='__main__':
    if 'restore' in sys.argv:print(restore(input('Путь к резервной копии ZIP: ').strip('" ')))
    elif 'check' in sys.argv:
        try:r=Local().ask('Ответь результатом сложения 2 и 3.','Проверка',schema(result='integer'))
        except (Offline,ValueError) as e:sys.exit('Проверка не пройдена. '+str(e))
        need(r.get('result')==5,'Неожиданный ответ модели')
        print('Модель доступна.')
    else:
        from method05 import main
        main('watch')
