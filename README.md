# Ansible Scheduler

CLI для запуска Ansible playbook по расписанию через systemd. Нужны Linux с systemd, Python 3 и `/usr/bin/ansible-playbook`. Создание и удаление системных заданий выполняйте с правами root.

## Расписание

Сохраните файл `scheduler.csv` с именами хостов или групп из inventory и выражениями systemd `OnCalendar`.

```csv
limit;calendar
srv01;2026-12-15 22:00:00
production;weekly
testing;Mon..Fri *-*-* 08:00:00
```

Запускайте команды из рабочей директории Ansible-проекта.

```bash
# Сравнить CSV с сохранённым расписанием
python3 sheduler.py --check -f scheduler.csv

# Создать или обновить задания
sudo python3 sheduler.py -f scheduler.csv -i inventory.ini -p update.yml

# Удалить выбранные задания
sudo python3 sheduler.py --remove srv01 testing

# Удалить задания, которых нет в CSV
sudo python3 sheduler.py --prune -f scheduler.csv
```

`--check` показывает статусы `NEW`, `CHANGED`, `UNCHANGED` и `ORPHANED`. Задания с `ORPHANED` удаляются командой `--prune`. CSV только с заголовком удалит все задания планировщика при запуске с `--prune`.

При удалении таймер останавливается, а уже запущенный playbook может завершиться. Файлы `.timer` и `.service` хранятся в `/etc/ansible-scheduler/units/`.

```bash
systemctl list-timers 'ansible_*' --all
journalctl -u ansible_srv01.service
```

Лицензия GPL-3.0-or-later.
