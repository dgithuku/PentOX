# PentOX 0.5

A Debian-based system for penetration testing. Its core is the `pentox` command: engagement
workspaces, a scope guard, automatic evidence and client documents.

Only test systems you own or have written permission to test.

## Run PentOX on Windows, Mac or Linux

PentOX is a bootable disc image (ISO) that runs in a virtual machine on any of them. There is one
image per processor type: `amd64` for Intel and AMD, `arm64` for Apple Silicon and other ARM machines.

### 1. Get the image

Download it from this repository's **Releases** page. Check it against the package list next to it if
you want to know exactly what is inside.

If the image comes in parts, join them first. In Windows Command Prompt:

```
copy /b pentox-amd64.iso.part0+pentox-amd64.iso.part1 pentox-amd64.iso
```

On Mac or Linux: `cat pentox-amd64.iso.part* > pentox-amd64.iso`

To build it yourself instead, install Docker Desktop and run this in PowerShell, in this folder:

```
docker run --rm --privileged -v "${PWD}:/src" debian:trixie bash /src/os/build.sh
```

On Mac or Linux, use `"$PWD:/src"`. It builds for the machine it runs on, needs about 20 GB of free
space, and leaves the image in `os/out`. `--privileged` gives the build deep access to Docker's Linux
system; it needs that to create a system.

### 2. Start it

Create a virtual machine (VirtualBox or VMware on Windows, UTM on a Mac) with:

- Type: Debian 64-bit, 4 GB memory, 2 processors
- The ISO as its optical disc
- A new, empty 40 GB virtual disk

The start menu offers:

- **Try PentOX:** run it without installing. User `pentox`, password `live`.
- **Install PentOX:** put it on the disk (step 3).
- **Try PentOX, command line only.**

### 3. Install it

Choose **Install PentOX** in the start menu, or run `sudo pentox-install` while trying it. It asks for:

- keyboard, timezone, date and time
- your full name, user name and password
- the computer's name
- **desktop or command line only**
- the disk, and whether to encrypt it

It uses a whole disk of at least 16 GB and erases it. Nothing changes until the last question, which
starts on **No**. It cannot share a disk with Windows or another system. If you forget the encryption
passphrase, the data is gone.

To install without questions, for example on many machines, use `pentox-install --answers file.json`
with the keys listed at the top of `os/pkg/pentox-live/usr/sbin/pentox-install`. It erases the disk
without asking.

To try PentOX without installing but keep your files, run `pentox-persist` with an empty disk.

### 4. Update it

```
pentox-update
```

This brings everything up to date: new PentOX versions and features, Debian, the kernel and the tools.
Your engagements and personal settings stay. Home and the welcome screen say when a new PentOX version
is ready. Turn the firewall guard off first. If your repository is private, see **Setting up updates**.

## Making a new version

1. Change what you want, and describe it at the top of `CHANGELOG.md` under the new number.
2. Raise `VERSION` in `pentox/__init__.py` to the same number, and push to `main`.

GitHub then tests it, builds both images, adds them to the Releases page, and offers the new version to
every installed system. A push without a new number is only tested.

To add a tool, add its Debian package to `os/tools.txt`. Installed systems get it with the next version.
`os/desktop.txt` and `os/base.txt` hold the rest.

### Adding an app from another maker

Some apps are not in Debian, and their licence may not let us copy them. PentOX then fetches them from the
maker, like Visual Studio Code. Each app is one file in `os/pkg/pentox-desktop/usr/share/pentox/apps/`:

```
Name: Visual Studio Code
Package: code
URIs: https://packages.microsoft.com/repos/code
Suites: stable
Components: main
Key: https://packages.microsoft.com/keys/microsoft.asc
Fingerprint: BC528686B50D79E339D3721CEB3E94ADBE1229CF
Keyring: /usr/share/keyrings/microsoft.gpg
Source: /etc/apt/sources.list.d/vscode.sources
```

Take these from the maker's own installation page, and confirm the key's fingerprint in a second place on
their site. The maker needs a Debian repository on https. It may then supply that one package and nothing
else. Later versions of the app come with `pentox-update`.

An app that only has an installer, like Burp Suite, is described by its exact file instead:

```
Name: Burp Suite
Version: 2026.12.4
Size: 490 MB
Folder: /opt/BurpSuite
Download-amd64: https://...
SHA256-amd64: 6b734f...
Options: -q -overwrite -dir /opt/BurpSuite
```

Take the checksum from the maker's release page. For a newer version, change `Version`, the address and the
checksum, and release PentOX again.

Systems install new apps in the background after an update. `pentox-apps` shows the progress or tries
again. An app that you remove stays removed.

**Tor Browser** works differently. `pentox-tor-browser` puts it in the user's own folder when it is first
opened, because it updates itself there. Use it for your own browsing. Do not send a client's test through
Tor: it hides where the test came from, and the last relay can read anything that is not encrypted.

### Setting up updates, once

Updates are signed, so nobody else can send software to your systems.

1. On your own computer, in this folder: `bash os/make-key.sh` on PentOX or another Linux, or anywhere else
   `docker run --rm -it -v "${PWD}:/src" debian:trixie bash /src/os/make-key.sh`
2. Follow the three steps it prints: save the private part as the GitHub secret `PENTOX_SIGNING_KEY`,
   keep an offline copy, and commit `os/pentox-repo.asc`.
3. Raise `VERSION` and push. Images from that version on receive updates.

A system that you installed from an earlier image needs to be connected once. In a public repository:

```
curl -fsSLO https://raw.githubusercontent.com/dgithuku/PentOX/updates/connect.sh
sudo bash connect.sh
pentox-update
```

If the repository is private, each installed system also needs permission to read it, once:

1. On GitHub: **Settings > Developer settings > Fine-grained tokens**. Give the token only this
   repository, and only **Contents: Read-only**.
2. On the PentOX system, run `pentox-update --login` and paste it.

Anyone with that token can read the code, so make one for each computer and delete it if the computer is
lost. In a public repository, none of this is needed.

If you lose the private part, installed systems cannot receive PentOX updates until they get a new key by
hand. If someone else gets it, make a new one at once.

## The desktop

- **PentOX Home** opens at login and leads from scope to report: scope, missions, findings, documents,
  engagements and a security check. Everything it does is also a `pentox` command.
- **Top bar:** the active engagement, and whether the scope firewall is on (green), off (amber) or out
  of date (red, when the scope changed after `pentox guard on`).
- **Dock:** Home, terminal, browser, files, Wireshark, Pent Office and the security check.
- **Effects:** rounded corners, shadows and fades. On a slow computer, turn them off with
  `touch ~/.config/pentox/no-effects` and sign in again.
- **Screen lock:** after 10 minutes without use, and before sleep.

## Pent Office

Made from your own scope, findings and evidence. Files go to `~/pentox/<name>/documents`, and an
earlier version is never replaced.

```
pentox office check            # gaps, secrets, and other clients' names
pentox office report --pdf     # Word report, and a PDF
pentox office sheet            # Excel tracker for fixes
pentox office slides           # PowerPoint for the closing meeting
```

Passwords found in evidence are hidden. This looks for common patterns and can miss some, so always
read a document before you send it. LibreOffice opens all three; the command-line version of PentOX
makes them too, except the PDF.

## The command line

| Type | What you get |
|---|---|
| `home` | PentOX Home as a full-screen text app |
| `deck` | Split screen with a live status line. Detach with Ctrl+Space then `d`; `deck` brings it back |
| `hello` | The welcome screen: machine, network, engagement and firewall |
| `keys` | All shortcuts on one page |

As you type, a grey suggestion appears (right arrow accepts it), valid commands turn green and mistakes
red, Tab opens a menu, and Ctrl+R searches everything you ever ran. Start a command with a space to keep
it out of the history. The prompt shows the engagement and firewall state. Your own settings go in
`~/.zshrc`.

## Security

`pentox security` shows the real state of each protection and how to fix what is missing.

| Protection | How |
|---|---|
| Lost or stolen computer | Full-disk encryption, chosen during installation |
| Connections from the network | Blocked by default. `pentox-port open 8000` opens one for an hour |
| Known bugs | Debian security fixes install every day; nothing restarts by itself |
| Misbehaving programs | AppArmor profiles, where the program has one |
| Kernel attacks | Hidden addresses, no memory dumps, rarely used parts blocked |
| Someone at your desk | Screen lock, and the administrator password again after 5 minutes |
| Other users | Home folders are private |
| Finished client work | `pentox close` locks it in an encrypted archive, checks it, then offers to remove the working copy |

Not covered: Secure Boot is not supported, so turn it off in the computer's settings. Pentest tools run
with your own rights and are not isolated from your files. Nobody outside the project has reviewed
PentOX's security.

Everything PentOX adds is under `os/pkg`, laid out as it appears on the system.

## Install only the command

Needs Python 3.9 or later. On Windows PowerShell:

```
py -m venv $HOME\pentox-venv
& $HOME\pentox-venv\Scripts\pip install .
& $HOME\pentox-venv\Scripts\pentox --help
```

On Mac or Linux:

```
python3 -m venv ~/.pentox-venv
~/.pentox-venv/bin/pip install .
~/.pentox-venv/bin/pentox --help
```

On Windows, tools started with `pentox run` cannot show interactive screens, and the firewall
guard is not available. Both work inside the PentOX image.

## First lab

Use the address of your own practice VM in place of 192.168.56.101.

```
pentox new first-lab
pentox scope add 192.168.56.101
pentox run nmap -sV 192.168.56.101
pentox run nmap 8.8.8.8            # blocked: not in scope
pentox finding "Telnet is enabled" -s high --target 192.168.56.101 --run 1 --fix "Disable telnet, use SSH"
pentox note --lesson "Version scans show outdated services quickly"
pentox report
```

## Modes

| | Lab | Pro |
|---|---|---|
| For | Learning on your own machines | Authorised client work |
| Public addresses | Refused | Allowed when in scope |
| Needs | Nothing | Client, authorisation reference, end date |
| Report | Write-up with "What I learned" | Client report draft |

```
pentox new acme --pro --client "Acme Ltd" --auth "SOW-014" --until 2027-01-31
```

Pro mode records the authorisation reference. It cannot check that the authorisation is real.

## Two layers of scope control

1. `pentox run` reads the targets in a command and refuses anything out of scope. This is
   best effort: it does not see short names such as `dc01`, targets inside most files, or
   redirects a tool follows.
2. `pentox guard on` applies the scope as nftables rules, so other traffic is dropped whatever
   tool sends it. Use it for real work. It blocks browsing and updates until `pentox guard off`.
   On a lab VPN, add the server: `pentox guard on --allow <vpn server ip>`. Host names are
   resolved once, when the guard starts, and raw-packet tools may bypass these rules.

## Data

Everything is in `~/pentox/<name>/`, readable only by your user. Commands and output are saved as typed,
including any passwords in them. They are encrypted only if the disk is, or after `pentox close`.

## Tests

```
python3 -m unittest
```
