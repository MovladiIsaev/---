from model import *
import random, math
from xml.sax.saxutils import escape
from docx import Document
from docx.shared import Pt,RGBColor,Mm
from openpyxl import Workbook,load_workbook
from openpyxl.styles import PatternFill,Font,Alignment
from openpyxl.utils import get_column_letter
from pypdf import PdfReader
from pptx import Presentation
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph

def readfile(path):
    ext=path.suffix.lower()
    if ext=='.pdf':
        for i,page in enumerate(PdfReader(str(path)).pages,1):yield f'стр. {i}',page.extract_text() or ''
    elif ext=='.docx':
        doc=Document(path)
        for i,p in enumerate(doc.paragraphs,1):
            if p.text.strip():yield f'абз. {i}',p.text
        for i,table in enumerate(doc.tables,1):
            for j,row in enumerate(table.rows,1):yield f'табл. {i}, строка {j}',' | '.join(c.text for c in row.cells)
    elif ext=='.pptx':
        for i,s in enumerate(Presentation(path).slides,1):
            yield f'слайд {i}',' '.join(shape.text for shape in s.shapes if shape.has_text_frame)
    else:
        for i,line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(),1):
            if line.strip():yield f'строка {i}',line

def fragments(path,warnings):
    parts=[];labels=[]
    for label,raw in readfile(path):
        text=' '.join(clean(raw).split())
        if not text:
            warnings.append(path.name+' — '+label+' без читаемого текста')
            continue
        while text:
            cap=3250-sum(len(s)+1 for s in parts)
            if cap<1:
                yield span(labels),' '.join(parts)
                parts=[];labels=[];continue
            n=len(text) if len(text)<=cap else text.rfind(' ',0,cap)
            if n<1 and not parts:n=cap
            if cap<1 or n<1 or (cap<400 and len(text)>cap):
                yield span(labels),' '.join(parts)
                parts=[];labels=[];continue
            parts.append(text[:n]);labels.append(label);text=text[n:].strip()
    if parts:yield span(labels),' '.join(parts)

def span(labels):return labels[0]+(' – '+labels[-1] if labels[0]!=labels[-1] else '')

def sheet(wb,name,columns,widths,rows):
    ws=wb.create_sheet(name)
    ws.sheet_view.showGridLines=False;ws.freeze_panes='B2'
    for i,w in enumerate(widths,1):ws.column_dimensions[get_column_letter(i)].width=w
    for i,line in enumerate([columns]+rows,1):
        height=1
        for j,(value,width) in enumerate(zip(line,widths),1):
            c=ws.cell(i,j,value)
            if isinstance(value,str):c.data_type='s'
            c.font=Font(name='Calibri',size=11,color='FFFFFF' if i==1 else '18364C',bold=i==1 or j==1)
            c.fill=PatternFill('solid',fgColor='183D56' if i==1 else 'EDF5F6' if i%2==0 else 'FFFFFF')
            c.alignment=Alignment(wrap_text=True,vertical='center')
            height=max(height,sum(math.ceil((len(s)+1)/(.79*width)) for s in str(value).split('\n')))
        ws.row_dimensions[i].height=min(405,max(30,18*height+6))
    ws.auto_filter.ref=ws.dimensions
    return ws

def work():w=Workbook();w.remove(w.active);return w

def wording(q):
    left=[f'{i+1}) {x}' for i,x in enumerate(q['left'])]
    opts=[LETTERS[i]+') '+x for i,x in enumerate(q['options'])]
    return [q['stem']]+left+opts

def key(q):
    if q['t']<=3:return q['answer'][0]
    letters=[LETTERS[int(x)-1] for x in q['answer']]
    if q['t']==6:return ', '.join(str(i+1)+'–'+c for i,c in enumerate(letters))
    return ', '.join(letters)

def shuffle(q,rng):
    x=dict(q)
    if q['options']:
        order=list(range(len(q['options'])));rng.shuffle(order)
        x['options']=[q['options'][i] for i in order]
        x['answer']=[str(order.index(int(v)-1)+1) for v in q['answer']]
        if q['t']==7 and x['answer']==[str(i+1) for i in range(len(order))]:
            x['options'].reverse();x['answer'].reverse()
        need([x['options'][int(v)-1] for v in x['answer']]==[q['options'][int(v)-1] for v in q['answer']],'Неверная перестановка')
    return x

def bankfile(s,out):
    w=work();rows=[]
    for q in s['bank']:
        rows.append([q['id'],q['topic'],TYPES[q['t']-1],q['level'],q['skill'],'\n'.join(wording(q)),key(q),q['points'],'\n'.join(q['criteria']),q['why'],q['ref'],q['quote'],q['status'],'Да' if q.get('lock') else '',', '.join(q.get('used',[]))])
    sheet(w,'Задания',['Код','Тема','Тип','Уровень','Умение','Задание','Эталон','Баллы','Критерии','Пояснение','Источник','Цитата','Статус','Закреплено','Выпуски'],[11,26,22,18,26,62,38,10,35,38,37,48,25,15,22],rows)
    temp=out/'~банк.xlsx';w.save(temp);temp.replace(out/'Банк.xlsx')

def fontfiles():
    if 'Reg' in fm.getRegisteredFontNames():return
    for name,win,nix in [('Reg','arial.ttf','DejaVuSans.ttf'),('Bold','arialbd.ttf','DejaVuSans-Bold.ttf')]:
        path=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/win if os.name=='nt' else Path('/usr/share/fonts/truetype/dejavu')/nix
        fm.registerFont(TTFont(name,str(path)))

def print_pdf(path,head,sub,blocks,stamp):
    fontfiles()
    pdf=Canvas(str(path),pagesize=A4);width,height=A4
    pdf.setTitle(head+' / '+sub)
    def start():
        pdf.setFillColorRGB(.09,.23,.33);pdf.setFont('Bold',10)
        pdf.drawString(43,height-39,'ИИ-МЕТОДИСТ    /    '+stamp)
        pdf.setFont('Reg',9);pdf.drawRightString(width-43,height-39,sub)
        pdf.setStrokeColorRGB(.1,.52,.52);pdf.line(43,height-49,width-43,height-49)
        pdf.setFont('Bold',15);pdf.drawString(43,height-75,head[:52])
        pdf.setFont('Reg',9);pdf.drawRightString(width-43,27,'Страница '+str(pdf.getPageNumber()))
        return height-96
    y=start()
    for title,lines in blocks:
        if 'Ключи' in head and re.match(r'^\d+\.1 ',title) and y<height-96:pdf.showPage();y=start()
        pp=[]
        for i,x in enumerate([title]+lines):
            pp.append(Paragraph(escape(x),ParagraphStyle('a',fontName='Bold' if i==0 else 'Reg',textColor='#146363' if not i else '#152F44',fontSize=10.4 if i==0 else 10.7,leading=13.2)))
        heights=[v.wrap(width-86,730)[1]+1 for v in pp]
        if sum(heights)>y-46 and y<height-96:pdf.showPage();y=start()
        for v,h in zip(pp,heights):
            if y-h<40:pdf.showPage();y=start()
            y-=h;v.drawOn(pdf,43,y+2)
        y-=7
    pdf.save()
    need(len(PdfReader(path).pages)>0,'PDF не создан')

def print_doc(path,head,sub,blocks,stamp):
    doc=Document();s=doc.sections[0];s.page_width=Mm(210);s.page_height=Mm(297)
    s.top_margin=Mm(19);s.bottom_margin=Mm(18);s.left_margin=s.right_margin=Mm(18)
    n=doc.styles['Normal'];n.font.name='Arial';n.font.size=Pt(11)
    n.paragraph_format.space_after=Pt(1.5);n.paragraph_format.line_spacing=1.0
    s.header.paragraphs[0].text='ИИ-МЕТОДИСТ    /    '+stamp
    s.footer.paragraphs[0].text=sub
    title=doc.add_paragraph().add_run(head);title.bold=True;title.font.size=Pt(15)
    for t,lines in blocks:
        p=doc.add_paragraph();p.paragraph_format.space_before=Pt(8)
        r=p.add_run(t);r.bold=True;r.font.color.rgb=RGBColor.from_string('146363')
        for line in lines:
            p.paragraph_format.keep_with_next=True
            p=doc.add_paragraph(line)
    doc.save(path)
    need(len(Document(path).paragraphs)>len(blocks),'DOCX не прочитан')

def export(folder,name,plan,final=False,demo=False):
    stu=folder/'Студентам';teacher=folder/'Преподавателю'
    for x in (stu,teacher):x.mkdir(parents=True,exist_ok=True)
    tag='РА-'+str(plan['ra'])+'   /   ред. '+str(plan['rev'])
    stamp=('ДЕМО    /    ' if demo else '')+('ВЫПУСК' if final else 'ЧЕРНОВИК')
    instructions=['Впишите ответ','Обоснуйте ответ','Укажите да или нет','Выберите один ответ','Выберите все верные ответы','Соотнесите номера с буквами','Запишите буквы в верном порядке']
    rows=[];criteria=[];summary=[];kb=[]
    for v,variant in enumerate(plan['variants'],1):
        total=sum(q['points'] for q in variant)
        blocks=[(f'Вариант {v}    /    Баллов за работу: {total}' ,['Ф. И. О. _______________________________________     Группа __________'])]
        for i,q in enumerate(variant,1):
            code=f'{v}.{i}';t=q['t'];ans=key(q)
            blocks.append((str(i)+'. '+instructions[t-1]+'    /    '+str(q['points'])+' б.',wording(q)+(['_______________________________________________________']*3 if t==2 else ['Ответ ________________________________________'])))
            rows.append([v,i,q['id'],q['topic'],TYPES[t-1],ans,q['points'],q['why'],q['ref'],q['quote'],tag])
            for c in q['criteria']:criteria.append([v,i,c,1])
            kb.append((code+'    /    '+q['id']+'    /    '+str(q['points'])+' б.',[ans]+['1 балл — '+c for c in q['criteria']]+[q['why'],q['ref']]))
        summary.append([v,len(variant),total]+[sum(q['t']==n for q in variant) for n in range(1,8)])
        base=stu/f'Вариант_{v:02d}'
        for ext,fn in [('pdf',print_pdf),('docx',print_doc)]:
            fn(base.with_suffix('.'+ext),name+'   /   '+plan['term'],tag+'   /   Вариант '+str(v),blocks,stamp)
    w=work()
    sheet(w,'Ключи',['Вариант','№','Код','Тема','Тип','Ответ','Баллы','Обоснование','Источник','Цитата','Выпуск'],[12,7,10,23,21,47,10,45,33,45,20],rows)
    sheet(w,'Критерии',['Вариант','№','Содержание ответа','Баллы'],[12,8,78,11],criteria)
    sheet(w,'Сводка',['Вариант','Заданий','Баллов']+TYPES,[12,12,12]+[19]*7,summary)
    path=teacher/'Ключи.xlsx';w.save(path)
    check=load_workbook(path,read_only=True)
    need([r[5] for r in list(check['Ключи'].values)[1:]]==[r[5] for r in rows],'Ошибка ключей Excel')
    check.close()
    print_pdf(teacher/'Ключи.pdf',name+'   /   Ключи',tag,kb,stamp)
