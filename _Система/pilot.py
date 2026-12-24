"""Текст практикума и вспомогательная проверка для автономных тестов."""
from agent import Subject, now, paths_in, write, TYPES
import time
TEXT = ('В журнале каждой записи присваивают уникальный код. Поле «Дата» обязательно. '
        'Поле «Комментарий» можно оставить пустым. Редактор исправляет записи, '
        'проверяющий подтверждает их, архивариус хранит итоговую копию.\n'
        'Работу проводят строго по этапам. Сначала загружают таблицу, затем проверяют коды, '
        'после этого сохраняют отчёт. При повторе кода выпуск приостанавливают '
        'и сверяют обе строки с первичным журналом.')
def pilot(base,model):
    path=base/'_Пилот'/now()
    path.mkdir(parents=True)
    write(path/'Практикум.txt',TEXT)
    print('Проверка модели на примере из ТЗ. Это может занять несколько минут.',flush=True)
    a=Subject(path,model)
    start=time.monotonic()
    try:
        a.run(*paths_in(path))
        absent=[name for i,name in enumerate(TYPES,1) if not any(q['t']==i for q in a.s['bank'])]
        result='Охвачено типов заданий — '+str(7-len(absent))+' из 7.'
        if absent:result+=' Пропущены — '+', '.join(absent)+'.'
        report='\n'.join([result,model.name+' • '+str(model.calls)+' запросов • '+str(round(time.monotonic()-start,1))+' с',
              a.info(),'','Сверьте ответы и цитаты в «Банк.xlsx» с файлом «Практикум.txt».',
              'У Т7 ожидается порядок «загрузка таблицы → проверка кодов → сохранение отчёта».',
              'При ошибке связи запустите 03_Модель.cmd, затем 09_Проверка_ИИ.cmd.',
              'Каждый запуск создаёт отдельную папку. Этот пример не пополняет рабочие дисциплины.'])
        write(a.out/'Проверка модели.txt',report)
        print(report,flush=True)
        return a.out
    finally:a.db.close()
if __name__=='__main__':
    from method05 import main
    main('trial')
