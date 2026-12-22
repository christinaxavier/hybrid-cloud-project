# Cirrus - hybrid cloud console

A dashboard that deploys an application to a private cloud (a virtual machine on
your computer) or a public cloud (AWS), and manages the firewall for both. Every
deployment goes through Jenkins.

```
Dashboard (Flask) -> Jenkins -> Build -> Tests -> Docker image -> Deploy -> Status check
                                                                    |
                              Private: VirtualBox or Hyper-V VM, with Docker or K3s
                              Public:  AWS EC2 with Docker, or AWS Lambda
```

| Folder | Contents |
|---|---|
| `app.py`, `cirrus/` | Dashboard, firewall rules, Jenkins connection |
| `Jenkinsfile`, `Jenkinsfile.firewall` | The two pipelines |
| `pipeline/` | What each pipeline stage does |
| `sample_app/` | The application that gets deployed |
| `infra/` | Vagrant VM, AWS template, Kubernetes manifest |
| `jenkins/` | Script that installs and starts Jenkins |
| `tests/` | Automated tests |

Run all commands in PowerShell from the `hybrid-cloud` folder.

## 1. Dashboard

    python -m venv venv
    venv\Scripts\python -m pip install -r requirements-dev.txt
    venv\Scripts\python app.py

Open http://127.0.0.1:5000. Until Jenkins is connected, deployments are simulated
and labelled as simulated.

## 2. Private cloud

Install [VirtualBox](https://www.virtualbox.org) and
[Vagrant](https://developer.hashicorp.com/vagrant/install). The pipeline creates
the VM by itself. To manage it by hand:

    venv\Scripts\python -m pipeline.cli vm-up virtualbox
    venv\Scripts\python -m pipeline.cli vm-status virtualbox
    venv\Scripts\python -m pipeline.cli vm-destroy virtualbox

The VM has 1 CPU, 2 GB of memory and a 64 GB disk, at http://192.168.56.10. It
uses one CPU because two can freeze it at boot when Hyper-V, WSL 2 or Memory
Integrity is on. Set `CIRRUS_VM_CPUS` to change this.

Hyper-V needs Windows Pro, Enterprise or Education, with the feature turned on
and Jenkins started from an administrator terminal.

## 3. Jenkins

1. Start it. The first run downloads Java 21, Jenkins and the plugins.

       powershell -ExecutionPolicy Bypass -File jenkins\start-jenkins.ps1

2. Open http://127.0.0.1:8090. The page shows where to find the unlock password.
   Choose **Install suggested plugins**, then create your own admin user.
3. The jobs `cirrus-deploy` and `cirrus-firewall` are already there. They read
   the `main` branch on GitHub, so push changes before deploying them.
4. Click your name, then **Security**, and add an **API token**.
5. Copy `.env.example` to `.env`, fill in your user name and the token, and
   restart the dashboard. It should say "Connected to Jenkins".

## 4. AWS

1. Create an AWS account and turn on MFA. New accounts can take a while to activate.
2. Create an SSH key. Press Enter twice for no passphrase.

       ssh-keygen -t ed25519 -f $HOME\.ssh\cirrus-ec2

3. In the AWS console choose the region **Asia Pacific (Mumbai)**, open
   **CloudFormation**, and create a stack from `infra/aws/cirrus-stack.yaml`:
   - `PublicKey`: the contents of `cirrus-ec2.pub`
   - `AdminCidr`: your public IP followed by `/32`
4. When the stack is complete, copy `JenkinsUserName` from its **Outputs** tab. In
   **IAM > Users**, open that user and create an access key.
5. In Jenkins, open **Manage Jenkins > Credentials > System > Global** and add
   (not the credentials page under your own name, which jobs cannot read):

   | ID | Kind | Values |
   |---|---|---|
   | `cirrus-aws` | Username with password | access key ID, secret access key |
   | `cirrus-ec2-ssh` | SSH username with private key | `ubuntu`, contents of `cirrus-ec2` |

To use another region, start Jenkins with `-Region <region>`.

**The server can cost money while it exists. Delete the stack after the demo** to
remove everything it created. Never put keys in this repository; it is public.

## Firewall

- Rules are saved in the dashboard. **Apply** sends them to the selected server,
  and every deployment to a server applies them too.
- SSH can never be opened to everyone. The pipeline always keeps SSH open for its
  own address, so a rule change cannot lock it out.
- Security Groups can only allow traffic, so deny rules are private only.
- Lambda has no ports, so firewall rules do not apply to it.
- The app runs on the host's network because ports published by Docker bypass UFW.

## 5. Tests and demo

    venv\Scripts\python -m pytest

| # | Scenario | How to show it | Status on 22 Dec 2026 |
|---|---|---|---|
| 1 | Private, VirtualBox | Deploy, then **Open application** | Passed, with Docker and K3s |
| 2 | Private, Hyper-V | Deploy on Windows Pro or higher | Not tested: this PC has Windows Home |
| 3 | Public, EC2 | Deploy, then **Open application** | Passed |
| 4 | Public, Lambda | Deploy, then open the Jenkins log | Passed |
| 5 | Change the firewall | Delete the port 80 rule, apply, reload the app | Passed on the VM and EC2 |
| 6 | Jenkins pipeline | Open the log link during a deployment | Passed |
| 7 | Success and failure messages | Deploy to VirtualBox, then Hyper-V on Windows Home | Passed |

## If something goes wrong

| Message | What to do |
|---|---|
| Jenkins is not reachable | Start Jenkins (step 3) |
| Jenkins rejected the login | Check the user name and token in `.env` |
| Could not find credentials entry | Add the credential with exactly the ID shown |
| The app did not become healthy | Allow port 80, apply the rules, deploy again |
| No Cirrus EC2 server exists | Create the stack, in the region Jenkins uses |
