import argparse
import configparser
import csv
import os
import re
import subprocess


# Директория для хранения созданных systemd units
units_dir = "/etc/ansible-scheduler/units"
ansible_playbook = "/usr/bin/ansible-playbook"
unit_prefix = "ansible_"
unit_suffixes = (".timer", ".service")
max_unit_name_length = 255


def write_unit(file_path, content):
    # Проверяем, существует ли файл и изменилось ли его содержимое
    if os.path.isfile(file_path):
        with open(file_path, "r", encoding="utf-8") as file:
            if file.read() == content:
                return False

    # Создаём или обновляем файл
    with open(file_path, "w", encoding="utf-8") as file:
        file.write(content)

    print(f"Written: {file_path}")

    return True


def systemd_quote(value):
    # Экранируем специальные символы для ExecStart
    value = value.replace("\\", "\\\\")
    value = value.replace('"', '\\"')
    value = value.replace("%", "%%")
    value = value.replace("$", "$$")

    return f'"{value}"'


def create_systemd_timer(limit, calendar):
    # Формируем путь к файлу таймера
    file_path = os.path.join(
        units_dir, f"{unit_prefix}{limit}.timer"
    )

    # Формируем содержимое таймера
    content = f"""[Unit]
Description=Ansible scheduled job for {limit}

[Timer]
OnCalendar={calendar}
Persistent=false

[Install]
WantedBy=timers.target
"""

    return write_unit(file_path, content)


def create_systemd_service(limit, inventory, playbook):
    # Формируем путь к файлу сервиса
    file_path = os.path.join(
        units_dir, f"{unit_prefix}{limit}.service"
    )

    # Текущая рабочая директория Ansible-проекта
    working_dir = os.getcwd().replace("%", "%%")

    # Формируем команду запуска Ansible
    content = f"""[Unit]
Description=Ansible scheduled job for {limit}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
WorkingDirectory={working_dir}
ExecStart={ansible_playbook} -i {systemd_quote(inventory)} {systemd_quote(playbook)} --limit {systemd_quote(limit)}
"""

    return write_unit(file_path, content)


def register_systemd_units(limit, timer_changed):
    # Получаем пути к созданным файлам
    service_path = os.path.join(
        units_dir, f"{unit_prefix}{limit}.service"
    )

    timer_path = os.path.join(
        units_dir, f"{unit_prefix}{limit}.timer"
    )

    timer_name = f"{unit_prefix}{limit}.timer"

    # Проверяем, был ли таймер уже запущен
    timer_active = subprocess.run(
        ["systemctl", "is-active", "--quiet", timer_name]
    ).returncode == 0

    # Регистрируем сервис в systemd
    subprocess.run(
        ["systemctl", "link", service_path],
        check=True
    )

    # Регистрируем и запускаем таймер
    subprocess.run(
        ["systemctl", "enable", "--now", timer_path],
        check=True
    )

    # Если расписание активного таймера изменилось,
    # перезапускаем таймер
    if timer_changed and timer_active:
        subprocess.run(
            ["systemctl", "restart", timer_name],
            check=True
        )

    print(f"Registered: {timer_name}")


def validate_limit(limit):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", limit):
        raise ValueError(f"Invalid limit: {limit}")

    if len(f"{unit_prefix}{limit}.service") > max_unit_name_length:
        raise ValueError(f"Limit is too long: {limit}")


def read_csv(file_path):
    # Словарь для хранения расписания из CSV
    csv_schedule = {}

    with open(
        file_path, "r", encoding="utf-8-sig", newline=""
    ) as file:

        reader = csv.DictReader(file, delimiter=";", strict=True)

        # Проверяем заголовки CSV
        if reader.fieldnames != ["limit", "calendar"]:
            raise ValueError(
                "Expected CSV headers: limit;calendar"
            )

        for row in reader:
            if None in row or None in row.values():
                raise ValueError(
                    f"CSV line {reader.line_num}: expected exactly two fields"
                )

            limit = (row["limit"] or "").strip()
            calendar = (row["calendar"] or "").strip()

            validate_limit(limit)

            # Проверяем, что расписание не пустое
            # и не содержит переносов строк
            if not calendar or "\n" in calendar or "\r" in calendar:
                raise ValueError(f"Invalid calendar: {calendar}")

            # Проверяем наличие дубликатов
            if limit in csv_schedule:
                raise ValueError(f"Duplicate limit: {limit}")

            # Проверяем календарное выражение средствами systemd
            subprocess.run(
                ["systemd-analyze", "calendar", "--", calendar],
                stdout=subprocess.DEVNULL,
                check=True
            )

            # Добавляем хост или группу и расписание в словарь
            csv_schedule[limit] = calendar

    return csv_schedule


def get_managed_limits():
    if not os.path.isdir(units_dir):
        return set()

    limits = set()
    for filename in os.listdir(units_dir):
        name, suffix = os.path.splitext(filename)
        if not name.startswith(unit_prefix) or suffix not in unit_suffixes:
            continue

        limit = name[len(unit_prefix):]
        try:
            validate_limit(limit)
        except ValueError:
            continue

        path = os.path.join(units_dir, filename)
        if os.path.isfile(path) or os.path.islink(path):
            limits.add(limit)

    return limits


def get_systemd_schedule(limits):
    systemd_schedule = {}
    for limit in sorted(limits):
        file_path = os.path.join(units_dir, f"{unit_prefix}{limit}.timer")
        config = configparser.ConfigParser(interpolation=None)
        if config.read(file_path, encoding="utf-8"):
            systemd_schedule[limit] = config.get("Timer", "OnCalendar", fallback=None)

    return systemd_schedule


def check_schedule(file_path):
    # Получаем расписание из CSV
    csv_schedule = read_csv(file_path)

    # Получаем расписание из существующих таймеров
    managed_limits = get_managed_limits()
    systemd_schedule = get_systemd_schedule(managed_limits & csv_schedule.keys())

    # Сравниваем расписания
    for limit, calendar in csv_schedule.items():

        # Таймер ещё не существует
        if systemd_schedule.get(limit) is None:
            print(f"[NEW] {limit}: {calendar}")

        # Расписание существующего таймера изменилось
        elif systemd_schedule[limit] != calendar:
            print(
                f"[CHANGED] {limit}: "
                f"{systemd_schedule[limit]} -> {calendar}"
            )

        # Расписание не изменилось
        else:
            print(f"[UNCHANGED] {limit}")

    # Проверяем таймеры, которых больше нет в CSV
    for limit in sorted(managed_limits - csv_schedule.keys()):
        print(f"[ORPHANED] {limit}")


def remove_schedule(limits):
    limits = list(dict.fromkeys(limits))
    for limit in limits:
        validate_limit(limit)

    managed_limits = get_managed_limits()
    removed_files = False
    try:
        for limit in limits:
            if limit not in managed_limits:
                print(f"Not found: {limit}")
                continue

            paths = [os.path.join(units_dir, f"{unit_prefix}{limit}{suffix}")
                     for suffix in unit_suffixes]
            for path in paths:
                disable_managed_unit(path)

            for path in paths:
                try:
                    os.unlink(path)
                    removed_files = True
                except FileNotFoundError:
                    pass

            print(f"Removed: {limit}")
    finally:
        if removed_files:
            subprocess.run(["systemctl", "daemon-reload"], check=True)


def disable_managed_unit(path):
    unit_name = os.path.basename(path)
    fragment = subprocess.run(
        ["systemctl", "show", "--property=FragmentPath", "--value", unit_name],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.rstrip("\n")

    owned_path = os.path.join(os.path.realpath(units_dir), unit_name)
    if not fragment or os.path.realpath(fragment) != owned_path:
        return

    command = ["systemctl", "disable"]
    if path.endswith(".timer"):
        command.append("--now")
    subprocess.run([*command, unit_name], check=True)


def apply_schedule(file_path, inventory, playbook):
    # Читаем и проверяем расписание из CSV
    csv_schedule = read_csv(file_path)

    if not os.path.isfile(ansible_playbook) or not os.access(ansible_playbook, os.X_OK):
        raise ValueError(
            f"Ansible executable not found or not executable: {ansible_playbook}"
        )

    # Создаём директорию для systemd units
    os.makedirs(units_dir, exist_ok=True)

    # Создаём сервис и таймер для каждого задания из CSV
    for limit, calendar in csv_schedule.items():

        create_systemd_service(
            limit, inventory, playbook
        )

        timer_changed = create_systemd_timer(
            limit, calendar
        )

        register_systemd_units(
            limit, timer_changed
        )


def main():
    # Создаём аргументы командной строки
    parser = argparse.ArgumentParser(
        description="Ansible Scheduler"
    )

    parser.add_argument(
        "-i", "--inventory",
        help="Path to Ansible inventory"
    )

    parser.add_argument(
        "-p", "--playbook",
        help="Path to Ansible playbook"
    )

    parser.add_argument(
        "-f", "--file",
        default="scheduler.csv",
        help="Path to schedule CSV file"
    )

    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--check",
        action="store_true",
        help="Compare CSV schedule with existing timers"
    )
    modes.add_argument(
        "--remove",
        nargs="+",
        metavar="LIMIT",
        help="Remove jobs by host or group name",
    )
    modes.add_argument(
        "--prune",
        action="store_true",
        help="Remove jobs that are absent from the CSV",
    )

    args = parser.parse_args()

    try:
        if args.check:
            check_schedule(args.file)
        elif args.remove:
            remove_schedule(args.remove)
        elif args.prune:
            desired_schedule = read_csv(args.file)
            remove_schedule(sorted(get_managed_limits() - desired_schedule.keys()))
        else:
            apply_from_args(parser, args)
    except (
        ValueError, OSError, csv.Error, configparser.Error, subprocess.CalledProcessError
    ) as error:
        parser.exit(1, f"Error: {error}\n")


def apply_from_args(parser, args):
    # Для создания заданий обязательны inventory и playbook
    if not args.inventory or not args.playbook:
        parser.error(
            "-i and -p are required when applying a schedule"
        )

    # Преобразуем пути в абсолютные
    inventory = os.path.abspath(args.inventory)
    playbook = os.path.abspath(args.playbook)

    # Проверяем существование inventory
    if not os.path.exists(inventory):
        parser.error(f"Inventory not found: {inventory}")

    # Проверяем существование playbook
    if not os.path.isfile(playbook):
        parser.error(f"Playbook not found: {playbook}")

    # Создаём и регистрируем задания
    apply_schedule(
        args.file,
        inventory,
        playbook
    )


if __name__ == "__main__":
    main()
