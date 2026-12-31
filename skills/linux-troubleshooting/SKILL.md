---
name: linux-troubleshooting
version: 1.0.0
description: Linux (SUSE, RHEL, Ubuntu) server troubleshooting for SAP and application workloads
trigger:
  - category: "linux"
  - tags: ["linux", "suse", "rhel", "ubuntu", "os", "server"]
  - condition: "system == 'Linux'"
priority: 30
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# Linux Troubleshooting Skill

## Purpose
Provide systematic troubleshooting for Linux server issues affecting SAP and application workloads, covering SUSE Linux Enterprise, RHEL, and Ubuntu.

## Scope
Covers SLES 12/15, RHEL 7/8/9, Ubuntu 18.04/20.04/22.04 LTS.

## Common Issue Categories

### 1. System Performance
- **CPU**: High load, runaway processes, stolen cycles (VM)
- **Memory**: OOM killer, swap usage, huge pages, NUMA
- **Disk I/O**: Latency, throughput, IOPS saturation
- **Network**: Latency, packet loss, bandwidth, firewall

### 2. Service & Process Issues
- **systemd**: Failed units, dependency loops, timeout
- **SAP Services**: SAPHostAgent, SAPStartSrv, instance processes
- **Database**: HANA, ASE, MaxDB, PostgreSQL systemd units
- **Custom Apps**: Java, Python, Node.js services

### 3. Filesystem & Storage
- **Space**: `/`, `/usr/sap`, `/hana`, `/var/log` full
- **Inodes**: Exhausted inodes, small files
- **Permissions**: ACL, SELinux/AppArmor, sudo
- **Mounts**: NFS, CIFS, local, LVM, multipath

### 4. Network & Connectivity
- **Ports**: Listening, firewall, SELinux/AppArmor
- **DNS**: Resolution, `/etc/resolv.conf`, systemd-resolved
- **SSH**: Keys, config, timeouts, multiplexing
- **VPN/Tunnels**: WireGuard, OpenVPN, IPsec

### 5. Security & Compliance
- **Updates**: Kernel, packages, SAP kernel patches
- **Hardening**: CIS benchmarks, STIG, SAP security notes
- **Audit**: auditd, ausearch, aureport
- **Certificates**: Expiry, trust chain, OpenSSL

## Diagnostic Procedures

### 1. System Health Overview
```bash
# Quick health check
uptime && free -h && df -h / /usr/sap /hana /var/log 2>/dev/null

# Detailed view
htop  # or top -c
iostat -xz 1 5
vmstat 1 5
sar -u -r -d -n DEV 1 5  # if sysstat installed
```

### 2. Process & Service Analysis
```bash
# SAP processes
ps -ef | grep -E '(sap|hana|ase|postgres)' | grep -v grep

# Systemd status
systemctl list-units --state=failed
systemctl status SAP<SID>_<instance>
journalctl -u SAP<SID>_<instance> -n 100 --no-pager

# Resource usage per process
pidstat -u -r -d -p <PID> 1 5
```

### 3. Memory & Swap
```bash
# Memory details
cat /proc/meminfo
free -h

# Swap usage
swapon -s
cat /proc/sys/vm/swappiness

# Huge pages (critical for HANA)
cat /proc/meminfo | grep -i huge
cat /proc/sys/vm/nr_hugepages

# OOM killer events
dmesg -T | grep -i "out of memory\|oom_kill"
journalctl -k | grep -i oom
```

### 4. Disk I/O
```bash
# Disk usage
df -hT
df -i  # inodes

# I/O statistics
iostat -xmt 1 10
iotop -o  # requires root

# LVM / multipath
lvs -o +devices
multipath -ll

# Filesystem errors
dmesg -T | grep -i -e error -e fail -e abort
smartctl -a /dev/sdX  # check SMART
```

### 5. Network
```bash
# Port listening
ss -tulpn | grep -E '(3200|3300|5000|8000|443|22)'

# Connections
netstat -tunap | grep ESTABLISHED

# DNS
dig +short <hostname>
cat /etc/resolv.conf

# Firewall
firewall-cmd --list-all  # RHEL/Fedora
ufw status verbose      # Ubuntu
iptables -L -n -v

# Latency test
ping -c 5 <target>
mtr -r -c 10 <target>
```

### 6. Log Analysis
```bash
# System logs
journalctl -p err -n 50 --no-pager
journalctl -u <service> -n 100 --no-pager

# SAP logs
tail -f /usr/sap/<SID>/<instance>/work/dev_*
ls -la /usr/sap/<SID>/SYS/global/security/

# HANA traces
ls -la /usr/sap/<SID>/HDB<inst>/<host>/trace/

# Audit
ausearch -ts today -k sap  # if audit rules exist
```

## Common Issues & Resolutions

### High CPU / Load
| Cause | Check | Resolution |
|-------|-------|------------|
| Runaway process | `top -c`, `pidstat` | Kill/restart, investigate root cause |
| SAP work processes | `dpmon` or SM50 | Check for infinite loops, long SQL |
| Backup/compression | `iotop`, `ps` | Reschedule, limit bandwidth |
| Kernel threads | `ps -eo pid,comm,pcpu` | Check for kswapd, kworker issues |

### Memory Pressure / OOM
| Symptom | Check | Resolution |
|-------|-------|------------|
| OOM killer | `dmesg \| grep oom` | Increase RAM, reduce swappiness, tune HANA |
| High swap | `free -h`, `swapon -s` | Add RAM, reduce `vm.swappiness` (10 for SAP) |
| Huge pages | `/proc/meminfo` | Configure `vm.nr_hugepages` for HANA |

### Disk Full
| Location | Check | Resolution |
|-------|-------|------------|
| `/` | `df -h /` | Clean `/tmp`, `/var/cache`, old kernels |
| `/usr/sap` | `du -sh /usr/sap/*` | Archive old traces, rotate logs |
| `/hana` | `hdbcons "mm files"` | Clean old backups, merge delta |
| `/var/log` | `journalctl --disk-usage` | `journalctl --vacuum-time=30d` |

### Service Won't Start
| Service | Check | Resolution |
|-------|-------|------------|
| SAP instance | `systemctl status`, `sapcontrol` | Check `dev_*` traces, ports, shared memory |
| HANA | `sapcontrol -nr <inst> -function StartSystem` | Check `nameserver`, `indexserver` traces |
| SAPHostAgent | `systemctl status saphostagent` | Reinstall: `saphostexec -install` |

## SAP-Specific Linux Tuning

### Kernel Parameters (`/etc/sysctl.d/99-sap.conf`)
```ini
# Memory
vm.swappiness = 10
vm.max_map_count = 2147483647
vm.nr_hugepages = <calculate for HANA>

# Network
net.core.somaxconn = 4096
net.ipv4.tcp_max_syn_backlog = 4096
net.ipv4.tcp_keepalive_time = 7200

# Filesystem
fs.file-max = 20000000
fs.aio-max-nr = 1048576
```

### Limits (`/etc/security/limits.d/99-sap.conf`)
```ini
# SAP user
<sid>adm soft nofile 1048576
<sid>adm hard nofile 1048576
<sid>adm soft nproc 1048576
<sid>adm hard nproc 1048576
<sid>adm soft memlock unlimited
<sid>adm hard memlock unlimited

# HANA
<sid>adm soft stack unlimited
<sid>adm hard stack unlimited
```

### SUSE Specific
```bash
# SUSE SAP tuning
saptune solution apply HANA
saptune daemon start
```

### RHEL Specific
```bash
# RHEL SAP tuning
dnf install tuned-profiles-sap
tuned-adm profile sap-hana
```

## Distribution-Specific Commands

### SUSE (SLES 12/15)
```bash
# Package management
zypper refresh && zypper update
zypper install -t pattern sap-hana

# Services
systemctl enable saptune
systemctl start saptune

# Firewall
SuSEfirewall2 or firewall-cmd
```

### RHEL (7/8/9)
```bash
# Subscription
subscription-manager register
subscription-manager attach --auto

# SAP packages
dnf install sap-hana-base sos

# Tuned
tuned-adm profile sap-hana
```

### Ubuntu (18.04/20.04/22.04)
```bash
# Updates
apt update && apt upgrade

# SAP packages
apt install sap-hana-client

# UFW
ufw allow 3200/tcp  # SAP
ufw allow 30015/tcp # HANA
```

## Integration Notes
- Triggers on `linux` category or OS-related tags
- Provides distribution-specific commands
- Includes SAP-specific tuning parameters
- Links to vendor documentation (SUSE, Red Hat, Ubuntu, SAP)