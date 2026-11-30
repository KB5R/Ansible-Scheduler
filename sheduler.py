import csv
import os
import subprocess


def create_systemd_timer(limit, calendar):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    timers_dir = os.path.join(base_dir, "timers")

    os.makedirs(timers_dir, exist_ok=True)

    file_path = os.path.join(
        timers_dir, f"ansible_{limit}.timer"
    )

    content = f"""[Unit]
Description=Ansible scheduled job for {limit}

[Timer]
OnCalendar={calendar}
Persistent=false

[Install]
WantedBy=timers.target
"""

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"Created: {file_path}")

def create_systemd_service(limit):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    timers_dir = os.path.join(base_dir, "timers")

    os.makedirs(timers_dir, exist_ok=True)

    file_path = os.path.join(
        timers_dir, f"ansible_{limit}.service"
    )

    content = f"""[Unit]
Description=Ansible scheduled job for {limit}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
WorkingDirectory=/opt/ansible
ExecStart=/usr/bin/ansible-playbook -i inventory.ini update.yml --limit {limit}
"""

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"Created: {file_path}")



def read_csv():
    with open("scheduler.csv", "r", encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter=";")

        for row in reader:
            limit = row["limit"]
            calendar = row["calendar"]

            create_systemd_service(limit)
            create_systemd_timer(limit, calendar)

def main():
    read_csv()


if __name__ == "__main__":
    main()