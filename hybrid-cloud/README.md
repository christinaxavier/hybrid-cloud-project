# Cirrus - hybrid cloud console

## Run it (Phase 1)
    python -m venv venv
    venv\Scripts\activate          (Windows)
    pip install -r requirements.txt
    python app.py                  -> open http://127.0.0.1:5000

Deployments are simulated for now. Firewall rules are stored in data.json.

## Schedule (deadline 23 Dec)
Thu 17  Phase 1 dashboard (this) + create AWS account
Fri 18  Phase 2 private cloud: VirtualBox + Vagrant + Docker
Sat 19  Phase 3 EC2 + start Phase 4 firewall
Sun 20  Phase 4 firewall (UFW + Security Groups) + start Phase 5 Jenkins
Mon 21  Phase 5 Jenkins pipeline + Phase 6 Lambda
Tue 22  Phase 7 Hyper-V/K3s (stretch) + Phase 8 testing, screenshots, demo recording
Wed 23  Buffer + submit
