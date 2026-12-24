"""Автозапуск наблюдения ИИ-Методиста 0.5 при входе пользователя в Windows."""
import os
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    launcher = root / '04_Запуск.cmd'
    folder = Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Startup'
    target = folder / 'Metodist-local.cmd'

    # Сохраняем формат уже созданной записи. Сценарий 04 запускает режим watch без меню.
    path = str(launcher).replace('%', '%%')
    contents = f'@echo off\r\nchcp 65001 >nul\r\nstart "Metodist" /min "{path}"\r\n'.encode('utf-8')
    print('ИИ-Методист 0.5 • Наблюдение за дисциплинами при входе в Windows')
    print('Сценарий запуска —', launcher)
    if target.is_symlink() or target.exists():
        if target.is_symlink() or not target.is_file() or target.read_bytes() != contents:
            raise SystemExit('Обнаружена другая запись автозапуска с таким именем. Изменения не внесены.')
        if input('Автозапуск включён. Для отключения введите ДА: ').strip().casefold() == 'да':
            target.unlink()
            print('Автозапуск отключён. Работающее наблюдение можно остановить сочетанием Ctrl+C.')
        return

    if not launcher.is_file() or not (root / '_Система' / 'method05.py').is_file():
        raise SystemExit('Для автозапуска нужны 04_Запуск.cmd и _Система\\method05.py. Проверьте комплект 0.5.')
    if input('Автозапуск отключён. Для включения введите ДА: ').strip().casefold() == 'да':
        with target.open('xb') as file:
            file.write(contents)
        print('Автозапуск включён. Для отключения снова откройте 08_Автозапуск.cmd.')


if __name__ == '__main__':
    main()
