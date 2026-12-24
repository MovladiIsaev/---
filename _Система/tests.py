"""Portable smoke tests. Uses prepared records and a local test double, never a live model."""
import unittest
from demo import *
from unittest.mock import patch
from zipfile import ZipFile

class Fixture:
    calls=0
    def ask(self,task,data,form):
        self.calls+=1
        if 'Изучи фрагмент' in task:return dict(topic='Практикум',summary='Сведения',conflict='')
        if 'Составь' in task:
            t=next(i for i,r in enumerate(RULES,1) if r in task)
            q=deepcopy(self.records[t]);self.sol=q['answer']
            return dict(q,possible=True)
        if 'Сравни вопрос' in task:return dict(duplicate=False)
        if 'Реши' in task:
            assert 'answer' not in data['задание']
            return dict(valid=True,answer=self.sol)
        return dict(valid=True)

class TestAgent(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.r=Path(self.tmp.name)
        self.a=seed(self.r/'Тест 1')
        self.f=Fixture()
        self.f.records={q['t']:q for q in self.a.s['bank']}
    def tearDown(self):
        self.a.db.close();self.tmp.cleanup()
    def test_import_formats(self):
        file=self.r/'файл'
        for ext in ('.md','.txt'):
            write(file.with_suffix(ext),'Пример текста')
        doc=Document();doc.add_paragraph('Пример');doc.save(file.with_suffix('.docx'))
        prs=Presentation();slide=prs.slides.add_slide(prs.slide_layouts[0]);slide.shapes.title.text='Пример';prs.save(file.with_suffix('.pptx'))
        print_pdf(file.with_suffix('.pdf'),'Дисциплина','урок',[('Пример',['Исходник'])],'ТЕСТ')
        for ext in EXT:self.assertIn('Пример',list(fragments(file.with_suffix(ext),[]))[0][1])
    def test_cycle(self):
        a=self.a;a.command('Собери РА-1, четыре варианта по семь вопросов')
        orig=a.s['plans']['1']['variants']
        a.command('В варианте 2 замени вопрос 5')
        mod=a.s['plans']['1']['variants']
        self.assertEqual(sum(q['id']!=r['id'] for x,y in zip(orig,mod) for q,r in zip(x,y)),1)
        with self.assertRaises(ValueError):a.command('Утверждаю РА-1, редакция 1')
        path=Path(a.command('Утверждаю РА-1, редакция 2'))
        self.assertEqual(len(list(path.rglob('*.*'))),10)
        w=load_workbook(path/'Преподавателю/Ключи.xlsx')
        self.assertEqual(w['Ключи'].max_row,29)
        for i,v in enumerate(mod,1):
            self.assertEqual([x['t'] for x in v],list(range(1,8)))
            stem=path/'Студентам'/f'Вариант_{i:02d}'
            txt=' '.join(p.text for p in Document(stem.with_suffix('.docx')).paragraphs)
            text=' '.join(p.extract_text() for p in PdfReader(stem.with_suffix('.pdf')).pages)
            self.assertNotIn('Ключи',txt+text)
            for j,q in enumerate(v,1):
                self.assertIn(q['stem'],txt)
                self.assertIn(norm(q['stem']),norm(text))
                self.assertEqual(w['Ключи'].cell(1+7*(i-1)+j,6).value,key(q))
        self.assertIn('не хватает',a.command('Подготовь пересдачу РА-1'))
        self.assertTrue(Path(a.command('Повтори экспорт РА-1')).exists())
    def test_boundary(self):
        for v in [3,11]:
            with self.assertRaises(ValueError):self.a.command(f'Собери РА-2, {v} вариантов по 7 вопросов')
        self.assertIn('не хватает',self.a.command('Собери РА-2, 10 вариантов по 7 вопросов'))
        with self.assertRaises(ValueError):self.a.command('Собери РА-2, 4 варианта по 6 вопросов')
    def test_full_size(self):
        a=self.a
        for t in range(1,8):
            for i in range(15):
                q=deepcopy(self.f.records[t]);q['stem']=str(i+100)+' '+q['stem'];q['topic']='Тема Б' if i<10 else 'Работа с данными'
                a.add(q,q['fid'],q['index'])
        for ra,v in [('1',4),('2',10)]:
            a.command(f'Собери РА-{ra}, {v} вариантов по 14 вопросов')
            vs=a.s['plans'][ra]['variants']
            self.assertEqual(len({q['id'] for x in vs for q in x}),14*v)
            for x in vs:
                self.assertEqual(sum(q['points'] for q in x),24)
                self.assertEqual(Counter(q['topic'] for q in x)['Тема Б'],7)
    def test_shuffle(self):
        for q in self.a.s['bank']:
            for i in range(10):
                out=shuffle(q,random.Random(i))
                if q['t']>=4:self.assertEqual([out['options'][int(j)-1] for j in out['answer']],[q['options'][int(j)-1] for j in q['answer']])
    def test_source_change(self):
        folder=self.r/'Вторая дисциплина';folder.mkdir()
        a=Subject(folder,self.f)
        try:
            path=folder/'1.txt';write(path,'\n'.join(q['quote'] for q in self.f.records.values()))
            a.run(*paths_in(folder))
            self.assertEqual(len(a.s['bank']),7)
            calls=self.f.calls;path.rename(folder/'2.txt')
            shutil.copyfile(folder/'2.txt',folder/'3.txt')
            a.run(*paths_in(folder))
            self.assertEqual(self.f.calls,calls)
            (folder/'2.txt').unlink();(folder/'3.txt').unlink()
            a.run(*paths_in(folder))
            self.assertTrue(all(x['status']=='Источник изменён' for x in a.s['bank']))
        finally:a.db.close()
    def test_resume(self):
        folder=self.r/'Вторая';folder.mkdir()
        a=Subject(folder,self.f)
        try:
            write(folder/'1.txt','\n'.join(q['quote'] for q in self.f.records.values()))
            with patch.object(self.f,'ask',side_effect=Offline('обрыв')):
                a.run(*paths_in(folder))
            self.assertTrue(a.s['paused'])
            a.db.close();a=Subject(folder,self.f)
            write(folder/'Команда.txt','Продолжить')
            a.run(*paths_in(folder))
            self.assertEqual(len(a.s['bank']),7)
            self.assertEqual(len(a.s['done']),1)
        finally:a.db.close()
    def test_bad_keys(self):
        for t in range(1,8):
            q=deepcopy(self.f.records[t])
            q['answer']=[]
            with self.assertRaises(ValueError):validate(q,q['quote'])
        q=deepcopy(self.f.records[4]);q['answer']=['1','2']
        with self.assertRaises(ValueError):validate(q,q['quote'])
        q=deepcopy(self.f.records[2]);q['criteria']=[]
        with self.assertRaises(ValueError):validate(q,q['quote'])
        q=deepcopy(self.f.records[2])
        with self.assertRaises(ValueError):validate(q,'Другое содержание.')
    def test_restore(self):
        import agent
        with patch.object(agent,'HERE',self.r):
            out=restore(self.a.backup())
            self.assertTrue((out/'Банк.xlsx').exists())
            w=load_workbook(out/'Банк.xlsx')
            self.assertEqual(w['Задания'].max_row,36)
    def test_locked(self):
        a=self.a;a.command('Собери РА-1')
        id=a.s['plans']['1']['variants'][0][0]['id'];a.command('Закрепи '+id)
        with self.assertRaises(ValueError):a.command('Замени вопрос 1 в варианте 1')
        a.command('Отклони '+id)
        with self.assertRaises(ValueError):a.command('Утверждаю РА-1, редакция 1')
    def test_model_limit(self):
        model=Local();model.limit=0
        with self.assertRaises(Limit):model.ask('','',{})
    def test_partial(self):
        a=self.a;pool=[q for q in a.s['bank'] if q['t']==7]
        for q in pool[-2:]:q['status']='На проверке'
        first=a.command('Собери РА-1, темы 1, 4 варианта по 7 вопросов')
        self.assertIn('не хватает 1',first)
        self.assertFalse(a.s['plans'])
        slots=deepcopy(a.s['pending_slots'])
        a.command('Разреши '+pool[-2]['id'])
        a.command('Продолжить')
        self.assertEqual(slots,a.s['plans']['1']['slots'])
        self.assertFalse(a.s['pending'])
        self.assertEqual(28,len({q['id'] for v in a.s['plans']['1']['variants'] for q in v}))
    def test_updated(self):
        folder=self.r/'Редакции';folder.mkdir()
        a=Subject(folder,self.f)
        try:
            path=folder/'1.txt'
            body='\n'.join(q['quote'] for q in self.f.records.values())
            write(path,body)
            a.run(*paths_in(folder))
            write(path,body.replace(self.f.records[7]['quote'],'Нет сведений о порядке действий.'))
            a.run(*paths_in(folder))
            self.assertEqual([q['t'] for q in a.s['bank'] if q['status'] in OK],list(range(1,7)))
            self.assertEqual(sum(q['status']=='Источник изменён' for q in a.s['bank']),7)
        finally:a.db.close()
    def test_pilot_offline(self):
        from pilot import pilot
        self.f.name='Имитация обрыва'
        with patch.object(self.f,'ask',side_effect=Offline('обрыв')):
            out=pilot(self.r,self.f)
        self.assertIn('0 из 7',(out/'Проверка модели.txt').read_text(encoding='utf-8-sig'))
    def test_conflict(self):
        folder=self.r/'Противоречие';folder.mkdir()
        a=Subject(folder,self.f)
        try:
            write(folder/'1.txt','Утверждаю РА-1, редакция 1. Поле обязательно.')
            with patch.object(self.f,'ask',return_value=dict(topic='Данные',summary='Сведения',conflict='Поле необязательно или обязательно')):
                a.run(*paths_in(folder))
            self.assertFalse(a.s['plans']);self.assertFalse(a.s['bank'])
            self.assertIn('Расхождение',(a.out/'Журнал.txt').read_text(encoding='utf-8-sig'))
        finally:a.db.close()
    def test_repair(self):
        class Bad:
            count=0
            def ask(self,*args):
                self.count+=1
                return dict(possible=True,**deepcopy(rec))
        bad=Bad();rec=self.f.records[5]
        q,err=generate(bad,dict(text='Здесь нет цитаты'),5,[],'Учебный пример',lambda x:None)
        self.assertIsNone(q);self.assertEqual(bad.count,3)
if __name__=='__main__':unittest.main(verbosity=2)
