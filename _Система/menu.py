import os,sys
from pathlib import Path
from agent import RUN,write
names=sorted(d for d in RUN.iterdir() if d.is_dir() and not d.name.startswith(('_','.')) and d.resolve().parent==RUN)
if not names:sys.exit('Создайте папку дисциплины рядом с этим ярлыком и поместите в неё лекции.')
for i,p in enumerate(names,1):print(i,p.name)
n=input('Номер дисциплины: ').strip()
if not n.isdecimal() or not 1<=int(n)<=len(names):sys.exit('Дисциплина не выбрана.')
p=names[int(n)-1]
print('Примеры команд:\nПокажи банк\nСобери РА-1, 4 варианта по 7 вопросов\nВ РА-1 в варианте 2 замени вопрос 5\nУтверждаю РА-1, редакция 2\nПродолжить')
text=input('Введите команду: ').strip()
if not text:sys.exit()
target=p/'Команда.txt'
if target.exists():sys.exit('Предыдущая команда ещё не принята. Проверьте запуск агента.')
with target.open('x',encoding='utf-8-sig') as file:file.write(text)
print('Команда записана. При работающем агенте ответ появится в «_Результаты / Отчёт.txt».')
if (p/'_Результаты').is_dir():os.startfile(p/'_Результаты')
