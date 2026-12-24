"""Регрессии проверки источника и ключей 0.5. Не обращаются к Ollama."""
import random
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import method05 as m
from documents import shuffle
from model import validate


def question(t, passage, options, key, left=(), stem='Выберите правильный ответ.', kind='текст'):
    parts = [passage] if isinstance(passage, str) else list(passage)
    return dict(t=t, stem=stem, quote=parts[0], evidence=parts, topic='Учебный пример',
                options=list(options), answer=list(key), left=list(left), kind=kind,
                criteria=[], why='Ответ следует из текста.', skill=m.SKILL[t-1])


def verify(q):
    text = ' '.join(q['evidence'])
    return m.assess(validate(q, text), text)


class TestSingle(unittest.TestCase):
    def setUp(self):
        self.q = question(4, 'Один блок содержит ровно 16 записей.',
                          ['8 записей','16 записей','32 записи'], '2',
                          stem='Сколько записей в одном блоке?')

    def test_list_not_distractors(self):
        q = question(4, 'Появились первые языки высокого уровня (Fortran, COBOL, Algol).',
                     ['Fortran','COBOL','Algol'], '1', stem='Какой язык относится к первым языкам высокого уровня?')
        with self.assertRaisesRegex(ValueError, 'Т4'):
            verify(q)

    def test_exact_fact_and_shuffling(self):
        for seed in range(8):
            verify(shuffle(self.q, random.Random(seed)))
        self.q['answer']=['3']
        with self.assertRaisesRegex(ValueError, 'Т4'):
            verify(self.q)

    def test_independent_verdicts(self):
        for middle,last,valid in [('подтверждён','исключён',True), ('подтверждён','подтверждён',False),
                                  ('подтверждён','неясно',False), ('исключён','исключён',False)]:
            llm=Mock()
            llm.ask.side_effect=[{'оценка':d} for d in ['исключён',middle,last]]
            if valid:
                m.independent(llm,self.q,self.q['quote'])
            else:
                with self.assertRaisesRegex(ValueError,'Т4'):
                    m.independent(llm,self.q,self.q['quote'])
            self.assertEqual(llm.ask.call_count,3)
            for call, option in zip(llm.ask.call_args_list, self.q['options']):
                self.assertEqual(call.args[1],{'цитата':self.q['quote'],'вопрос':self.q['stem'],'ответ':option})

    def test_generation_retries_ambiguous_answer(self):
        text = self.q['quote']
        llm=Mock()
        raw=dict(possible=True,stem=self.q['stem'],correct='16 записей',
                 wrong1='8 записей',wrong2='32 записи',why='Размер блока задан явно.')
        created=[]
        def reply(task, data, form):
            if 'possible' in form['properties']:
                created.append(data)
                if len(created)==1:
                    return dict(raw,wrong1='шестнадцать записей')
                return raw
            return {'оценка':'подтверждён' if data['ответ'] in (raw['correct'],'шестнадцать записей') else 'исключён'}
        llm.ask.side_effect=reply
        q,err=m.generate(llm,{'text':text},4,[],'Блоки',lambda _:None)
        self.assertEqual(err,'')
        self.assertEqual(len(created),2)
        self.assertIn('шестнадцать записей',created[1]['что исправить'])
        self.assertEqual(m.quality.ordered(q),['16 записей'])
        self.assertEqual(q['review_version'],'0.5')


class TestPairs(unittest.TestCase):
    def setUp(self):
        self.parts=['Редактор: исправляет записи в базе.', 'Проверяющий: утверждает итоговую версию.',
                    'Архивариус: хранит резервную копию.']
        self.q=question(6,self.parts,['Хранит резервную копию','Исправляет записи','Утверждает итоговую версию'],
                        '231',['Редактор','Проверяющий','Архивариус'],kind='определения')

    def test_separate_proofs(self):
        text=' '.join(self.parts)
        kind,seq=m.excerpts(text,6)[0]
        self.assertEqual(kind,'определения')
        self.assertEqual([text[a:b] for a,b in seq],self.parts)
        for seed in range(8):
            verify(shuffle(self.q, random.Random(seed)))

    def test_wrong_key_without_truncation(self):
        self.q['answer']=list('213')
        with self.assertRaisesRegex(ValueError,'Т6'):
            verify(self.q)

    def test_microprocessor_is_not_personalization(self):
        q=question(6, ['Микропроцессор: центральный процессор на одном кристалле.',
                       'Удешевление: вычисления стали доступнее.',
                       'Персонализация: компьютер для индивидуальной работы.'],
                   ['Центральный процессор на одном кристалле','Вычисления стали доступнее',
                    'Компьютер для индивидуальной работы'],'321',
                   ['Микропроцессор','Удешевление','Персонализация'],kind='определения')
        with self.assertRaisesRegex(ValueError,'Т6'):
            verify(q)
        verify(dict(q,answer=list('123')))

    def test_unsupported_and_truncated_descriptions(self):
        for option in ['Изобретение микр: Intel 4004','Хранит копию для','Весь процессор помещён на кристалле']:
            self.q['options'][0]=option
            with self.assertRaisesRegex(ValueError,'Т6'):
                verify(self.q)

    def test_multiple_or_missing_matches(self):
        for valid, matrix in [(True,['2','3','1']),(False,['2','13','1']),
                              (False,['2','3','']),(False,['2','3','2']),(False,['1','3','2'])]:
            llm=Mock()
            llm.ask.side_effect=[{k:k in row for k in '123'} for row in matrix]
            if valid:
                m.independent(llm,self.q,' '.join(self.parts))
            else:
                with self.assertRaisesRegex(ValueError,'Т6'):
                    m.independent(llm,self.q,' '.join(self.parts))

    def test_roles_in_one_sentence(self):
        q=question(6,'Редактор исправляет записи, проверяющий подтверждает их, архивариус хранит итоговую копию.',
                   ['Исправляет записи','Подтверждает записи','Хранит итоговую копию'],'123',
                   ['Редактор','Проверяющий','Архивариус'])
        verify(q)


class TestOrder(unittest.TestCase):
    def setUp(self):
        self.source='Сначала загружают таблицу, затем проверяют коды, после этого сохраняют отчёт.'
        self.q=question(7,self.source,['Проверить коды','Сохранить отчёт','Загрузить таблицу'],'312',kind='порядок')

    def test_two_actions_and_condition_are_not_three_steps(self):
        text='Можно купить младшую модель, а позже перейти на старшую, без изменения программного обеспечения.'
        q=question(7,text,['Перейти на старшую модель','Без изменения программного обеспечения','Купить младшую модель'],'312',kind='порядок')
        with self.assertRaisesRegex(ValueError,'Т7'):
            verify(q)
        llm=Mock()
        item,reason=m.generate(llm,{'text':text},7,[],'Пример',lambda _:None)
        self.assertIsNone(item)
        self.assertIn('трёх',reason)
        llm.ask.assert_not_called()

    def test_conditions_lists_and_two_stages(self):
        for source in ['Сначала загрузите таблицу, затем проверьте коды, после этого без изменений в формате.',
                       'Сначала загрузите таблицу, затем проверьте коды, далее при наличии доступа.',
                       'Можно загрузить таблицу, проверить коды и сохранить отчёт.',
                       'Третье поколение использовало схемы. Четвёртое поколение использовало процессоры.']:
            self.assertFalse(m.excerpts(source,7),source)

    def test_action_and_order_binding(self):
        self.assertTrue(m.excerpts(self.source,7))
        self.assertTrue(m.excerpts(m.TEXT,7))
        for seed in range(8):
            verify(shuffle(self.q,random.Random(seed)))
        for key in ['123','213','132']:
            with self.assertRaisesRegex(ValueError,'Т7'):
                verify(dict(self.q,answer=list(key)))
        self.q['options'][1]='Без изменения отчёта'
        with self.assertRaisesRegex(ValueError,'Т7'):
            verify(self.q)

    def test_cycle_positive(self):
        data={'possible':True,'step1':'Загрузить таблицу','step2':'Проверить коды','step3':'Сохранить отчёт',
              'why':'В регламенте фиксирован порядок работы.'}
        def reply(task, body, form):
            if 'possible' in form['properties']:return data
            self.assertNotIn('answer',body)
            ids={v:k for k,v in body['варианты'].items()}
            return dict(valid=True,**{'step_'+str(i):ids[data['step'+str(i)]] for i in range(1,4)})
        llm=Mock()
        llm.ask.side_effect=reply
        q,reason=m.generate(llm,dict(text=self.source),7,[],'Тест',lambda _:None)
        self.assertEqual(reason,'')
        self.assertEqual(m.quality.ordered(q),[data[k] for k in ('step1','step2','step3')])

    def test_chronology(self):
        parts=['Первый этап — ручная обработка.', 'Второй этап — механические станки.',
               'Третий этап — электронные машины.']
        q=question(7,parts,['Электронные машины','Ручная обработка','Механические станки'],'231',kind='хронология')
        verify(q)
        q['evidence'][1]='Пятый этап — механические станки.'
        with self.assertRaisesRegex(ValueError,'Т7'):
            verify(q)


class TestPublish(unittest.TestCase):
    def test_legacy_rechecked_before_export(self):
        q=question(4,'Длина ленты составляет 10 метров.',['10 метров','5 метров','3 метра'],'1',
                   stem='Какова длина ленты?')
        q.update(fid='id',index=0,id='Q00001',review_version='0.4')
        subject=Mock()
        subject.get.return_value=q
        subject.source.return_value={'parts':[{'text':q['quote']}]}
        subject.llm.ask.return_value={'оценка':'подтверждён'}
        with patch.object(m.Engine05.__bases__[0],'publish') as export:
            with self.assertRaisesRegex(ValueError,'Т4'):
                m.Engine05.publish(subject,{'variants':[[deepcopy(q)]]},True)
            export.assert_not_called()
            self.assertEqual(subject.llm.ask.call_count,3)


if __name__=='__main__':
    unittest.main(verbosity=2)
