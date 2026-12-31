---
name: network-troubleshooting
version: 1.0.0
description: Network connectivity, performance, and security troubleshooting for SAP and enterprise environments
trigger:
  - category: "network"
  - tags: ["network", "connectivity", "firewall", "dns", "vpn", "latency"]
  - condition: "issue_type == 'connectivity'"
priority: 30
tools:
  - search_kb
  - search_similar_tickets
  - get_ticket
required_permissions:
  - read
---

# Network Troubleshooting Skill

## Purpose
Provide systematic network troubleshooting for connectivity, performance, and security issues affecting SAP and enterprise applications.

## Scope
Covers LAN, WAN, VPN, cloud connectivity, DNS, firewalls, load balancers, and SDN.

## Common Issue Categories

### 1. Connectivity Issues
- **Host Unreachable**: ICMP, TCP, application-level
- **Port Blocked**: Firewall, security groups, NACLs
- **Intermittent**: Flapping, MTU, duplex mismatch
- **DNS Resolution**: NXDOMAIN, timeout, wrong IP

### 2. Performance Issues
- **Latency**: RTT, jitter, serialization delay
- **Throughput**: Bandwidth saturation, QoS, window scaling
- **Packet Loss**: Congestion, errors, buffer bloat
- **Retransmissions**: TCP RTO, fast retransmit, SACK

### 3. SAP-Specific Network Requirements
- **SAP Protocol Ports**: 3200+ (dispatcher), 3300+ (gateway), 3600+ (message server)
- **HANA**: 30015 (SQL), 30017 (HTTP), 30041-30099 (internal)
- **SAP Router**: 3299 (SAProuter), SNC
- **SAP Cloud Connector**: 8443 (HTTPS), 50000+ (tunnel)

### 4. Firewall & Security
- **Stateful Inspection**: Connection tracking, timeouts
- **Application Layer**: Deep packet inspection, SSL inspection
- **Zero Trust**: Micro-segmentation, identity-based policies
- **DDoS Protection**: Rate limiting, scrubbing

### 5. Cloud & Hybrid Connectivity
- **VPN**: IPsec, SSL VPN, Azure VPN, AWS VPN
- **Direct Connect/ExpressRoute**: BGP, MTU, redundancy
- **SD-WAN**: Path selection, application awareness
- **VPC Peering/Transit Gateway**: Routing, CIDR overlap

## Diagnostic Procedures

### 1. Basic Connectivity Tests
```bash
# ICMP (if allowed)
ping -c 5 <target>
ping -s 1472 -M do <target>  # MTU test (1500 - 28 = 1472)

# TCP port test
nc -zv <target> <port>
nmap -p <port> <target>

# Application test
curl -v https://<target>:<port>/health
telnet <target> <port>
```

### 2. Latency & Path Analysis
```bash
# Traceroute
traceroute -n <target>
mtr -r -c 100 <target>  # My Traceroute (combines ping + traceroute)

# Path MTU discovery
tracepath <target>

# TCP latency
tcpping -c 10 <target> <port>  # or hping3
```

### 3. DNS Diagnostics
```bash
# Resolution
dig +short <hostname>
dig @8.8.8.8 <hostname>  # Test specific resolver
dig +trace <hostname>    # Full delegation path

# Reverse DNS
dig -x <IP>

# DNSSEC validation
dig +dnssec <hostname>

# Cache flush
systemd-resolve --flush-caches  # systemd
ipconfig /flushdns              # Windows
```

### 4. Packet Capture & Analysis
```bash
# tcpdump (Linux)
tcpdump -i eth0 -nn -s 0 -w capture.pcap host <IP> and port <port>
tcpdump -i eth0 -nn "tcp[tcpflags] & (tcp-syn|tcp-rst) != 0"  # SYN/RST only

# Wireshark filters
# sap: tcp.port == 3200 or tcp.port == 3300 or tcp.port == 3600
# hana: tcp.port == 30015
# http: http.request or http.response
# dns: dns
# tcp issues: tcp.analysis.retransmission or tcp.analysis.lost_segment
```

### 5. Firewall & Security Group Analysis
```bash
# Linux iptables
iptables -L -n -v
iptables -t nat -L -n -v

# AWS Security Groups (CLI)
aws ec2 describe-security-groups --group-ids sg-xxxxx
aws ec2 describe-network-acls --filters Name=vpc-id,Values=vpc-xxxxx

# Azure NSG
az network nsg rule list --nsg-name <nsg> -g <rg>

# GCP Firewall
gcloud compute firewall-rules list --filter="network:default"
```

### 6. Load Balancer & Proxy
```bash
# HAProxy stats
echo "show stat" | socat /var/run/haproxy.sock stdio

# NGINX
curl -s http://localhost/nginx_status

# AWS ALB/NLB
aws elbv2 describe-target-health --target-group-arn <arn>

# Health check verification
curl -v -H "Host: <app>" http://<lb-ip>/health
```

## Common Issues & Resolutions

### Connection Refused / Timeout
| Symptom | Cause | Resolution |
|---------|-------|------------|
| `Connection refused` | Service not listening | Check service status, port config |
| `Connection timed out` | Firewall/sg blocking | Check security groups, NACLs, host firewall |
| `No route to host` | Routing, VPC | Check route tables, VPC peering |
| `Host unreachable` | Host down, ICMP blocked | Verify host up, allow ICMP |

### High Latency
| Metric | Threshold | Action |
|--------|-----------|--------|
| RTT > 100ms (LAN) | > 1ms | Check switch, duplex, QoS |
| RTT > 200ms (WAN) | > 50ms | Check ISP, VPN, Direct Connect |
| Jitter > 30ms | > 10ms | QoS, buffer bloat, buffer sizing |
| Retransmissions > 1% | > 0.1% | Check congestion, MTU, buffer |

### DNS Issues
| Symptom | Cause | Resolution |
|---------|-------|------------|
| `NXDOMAIN` | Record missing | Add A/AAAA/CNAME record |
| `SERVFAIL` | Resolver error | Check upstream DNS, recursion |
| `Timeout` | Resolver down | Check DNS server, firewall |
| Wrong IP | Stale cache, split DNS | Flush cache, check views |

### MTU Issues
| Symptom | Test | Resolution |
|---------|------|------------|
| Large packets fail | `ping -s 1472 -M do` | Set MTU 9000 (jumbo), or 1450 (VPN) |
| Fragmentation | `df` bit set | Enable PMTUD, fix path MTU |

### VPN Issues
| Type | Common Causes | Resolution |
|------|---------------|------------|
| IPsec | Phase 1/2 mismatch, PFS, lifetime | Match proposals, check logs |
| SSL VPN | Cert expired, MTU, routes | Renew cert, lower MTU, add routes |
| Azure VPN | BGP, shared key, address space | Verify BGP peers, shared key |
| AWS VPN | Tunnel down, BGP, CIDR | Check tunnel status, BGP neighbors |

## SAP-Specific Network Ports

| Service | Port Range | Protocol | Notes |
|---------|------------|----------|-------|
| Dispatcher | 3200 + instance*10 | TCP | e.g., 3200, 3210, 3220 |
| Gateway | 3300 + instance*10 | TCP | RFC, CPIC |
| Message Server | 3600 + instance*10 | TCP | Load balancing |
| SAP Router | 3299 | TCP | SAProuter string |
| HANA SQL | 30015 + instance*10 | TCP | Indexserver |
| HANA HTTP | 30017 + instance*10 | HTTP | XS Engine |
| HANA Internal | 30041-30099 | TCP | Inter-node |
| SAP Cloud Connector | 8443 | HTTPS | Tunnel to cloud |
| SAP GUI | 3200/3300 | TCP | User access |

## Monitoring & Alerting

### Key Metrics
```promql
# Latency (P99)
histogram_quantile(0.99, rate(http_request_duration_seconds_bucket[5m]))

# Error rate
rate(http_requests_total{status=~"5.."}[5m]) / rate(http_requests_total[5m])

# TCP retransmissions
rate(node_network_retransmits_total[5m])

# Bandwidth utilization
rate(node_network_receive_bytes_total[5m]) / node_network_speed_bytes
```

### Alerting Rules
```yaml
# High latency
- alert: HighLatency
  expr: histogram_quantile(0.99, rate(http_request_duration_seconds_bucket[5m])) > 2
  for: 5m
  labels:
    severity: warning

# Connection errors
- alert: HighConnectionErrors
  expr: rate(tcp_connection_errors_total[5m]) > 0.1
  for: 2m
  labels:
    severity: critical

# DNS failures
- alert: DNSResolutionFailures
  expr: rate(dns_resolution_failures_total[5m]) > 0.05
  for: 5m
  labels:
    severity: warning
```

## Tools Reference

| Tool | Purpose | Platform |
|------|---------|----------|
| `ping` | Basic reachability | All |
| `traceroute` / `tracert` | Path discovery | Linux/Windows |
| `mtr` | Continuous path + latency | Linux |
| `tcpping` / `hping3` | TCP latency | Linux |
| `tcptraceroute` | TCP path | Linux |
| `nc` / `nmap` | Port scanning | All |
| `dig` / `nslookup` | DNS query | All |
| `tcpdump` / `Wireshark` | Packet capture | Linux/Windows |
| `ss` / `netstat` | Socket statistics | Linux/Windows |
| `iptables` / `firewall-cmd` | Firewall | Linux |
| `Test-NetConnection` | TCP/Trace | Windows PowerShell |
| `PathPing` | Latency + path | Windows |

## Integration Notes
- Triggers on `network` category or connectivity-related tags
- Provides platform-specific commands
- Includes SAP-specific port references
- Links to vendor documentation (Cisco, Palo Alto, Fortinet, cloud providers)