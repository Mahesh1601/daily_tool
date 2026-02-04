import argparse
import getpass
import os
import re
import shlex
import sys
import ssl
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from queue import Queue
from threading import Thread
from typing import Iterable
import smtplib


try:
	import paramiko  # type: ignore
except Exception:  # pragma: no cover
	paramiko = None

try:
	import openpyxl  # type: ignore
except Exception:  # pragma: no cover
	openpyxl = None

try:
	import matplotlib
	matplotlib.use("Agg")
	import matplotlib.pyplot as plt  # type: ignore
except Exception:  # pragma: no cover
	plt = None


def _safe_import_tkinter():
	try:
		import tkinter as tk
		from tkinter import messagebox
		from tkinter import ttk

		return tk, ttk, messagebox
	except Exception:
		return None, None, None


CONFIG_DEFAULT = "/mcp/config/bench/container_vm_mapping.cfg"


@dataclass(frozen=True)
class MountUsage:
	filesystem: str
	mountpoint: str
	percent_used: int


@dataclass(frozen=True)
class VmFinding:
	vm_ip: str
	mounts_over_threshold: list[MountUsage]
	mount_top_dirs: dict[str, list[str]]  # mountpoint -> formatted du lines


@dataclass(frozen=True)
class DBTableFinding:
	vm_ip: str
	oracle_path: str
	table_sizes: list[tuple[str, str]]  # (filename, size) in human readable format
	total_size: str


@dataclass(frozen=True)
class PinotFolderFinding:
	vm_ip: str
	folder_path: str
	size: str


def _require_paramiko() -> None:
	if paramiko is None:
		raise RuntimeError(
			"paramiko is required. Install with: py -m pip install paramiko"
		)


def _require_openpyxl() -> None:
	if openpyxl is None:
		raise RuntimeError(
			"openpyxl is required for Excel export. Install with: py -m pip install openpyxl"
		)


def _require_matplotlib() -> None:
	if plt is None:
		raise RuntimeError(
			"matplotlib is required for plotting. Install with: py -m pip install matplotlib"
		)


def _size_to_bytes(value: str) -> int:
	"""Converts human-readable size (e.g., 12G, 350M) to bytes."""
	s = (value or "").strip().upper()
	if not s:
		return 0
	match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?B?)?$", s)
	if not match:
		return 0
	num = float(match.group(1))
	unit = (match.group(2) or "").replace("B", "")
	factor = {
		"": 1,
		"K": 1024,
		"M": 1024**2,
		"G": 1024**3,
		"T": 1024**4,
		"P": 1024**5,
	}.get(unit, 1)
	return int(num * factor)


def _normalize_date(value: object) -> str:
	"""Returns YYYY-MM-DD from datetime/date/str values."""
	if isinstance(value, datetime):
		return value.strftime("%Y-%m-%d")
	try:
		from datetime import date as _date  # local import to avoid name clash
		if isinstance(value, _date):
			return value.strftime("%Y-%m-%d")
	except Exception:
		pass
	s = str(value or "").strip()
	if len(s) >= 10 and re.match(r"\d{4}-\d{2}-\d{2}", s):
		return s[:10]
	return s


def _bytes_to_gb_str(value: int) -> str:
	gb = value / (1024 ** 3)
	return f"{gb:.2f} GB"


def _parse_ips(lines: str) -> list[str]:
	ips: list[str] = []
	for raw in (lines or "").splitlines():
		s = raw.strip()
		if not s:
			continue
		# Support comma/space separated values on a line
		for token in re.split(r"[\s,]+", s):
			token = token.strip()
			if not token:
				continue

			host = token
			if "@" in host:
				host = host.split("@", 1)[1]
			host = host.strip()
			# Remove :port if present
			if re.fullmatch(r"\[.*\](:\d+)?", host):
				# IPv6 in brackets
				host = host[1 : host.index("]")]
			elif ":" in host and re.fullmatch(r"\d+\.\d+\.\d+\.\d+:\d+", host):
				host = host.split(":", 1)[0]
			# Skip invalid/overlong hostnames to avoid IDNA errors
			if not host or "/" in host:
				continue
			if len(host) > 253:
				continue
			labels = host.split(".")
			if any(len(lbl) > 63 for lbl in labels if lbl):
				continue
			if not re.fullmatch(r"[A-Za-z0-9._:-]+", host):
				continue
			ips.append(host)
	# unique, stable order
	seen: set[str] = set()
	out: list[str] = []
	for ip in ips:
		if ip not in seen:
			seen.add(ip)
			out.append(ip)
	return out


def _extract_vm_hosts_from_mapping(text: str) -> list[str]:
	# Expected lines look like: key=value
	# Example: mnc-admin=100.120.131.134
	#          ipv6nat=100.120.131.134
	hosts: list[str] = []
	for raw in (text or "").splitlines():
		line = raw.strip()
		if not line or line.startswith("#"):
			continue
		# Strip inline comments
		if "#" in line:
			line = line.split("#", 1)[0].strip()
		if "=" not in line:
			continue
		_k, v = line.split("=", 1)
		v = v.strip()
		if not v:
			continue
		# Some mappings may contain multiple entries
		hosts.append(v)
	return _parse_ips("\n".join(hosts))


def _extract_vm_by_keyword(text: str, keyword: str) -> list[str]:
	matches: list[str] = []
	for raw in (text or "").splitlines():
		line = raw.strip()
		if not line or line.startswith("#"):
			continue
		if "#" in line:
			line = line.split("#", 1)[0].strip()
		if "=" not in line:
			continue
		key, value = line.split("=", 1)
		if keyword.lower() in key.strip().lower():
			matches.append(value.strip())
	return _parse_ips("\n".join(matches))


def _ssh_connect_main(*, host: str, username: str, password: str, port: int, timeout: int):
	_require_paramiko()
	client = paramiko.SSHClient()  # type: ignore[attr-defined]
	client.set_missing_host_key_policy(paramiko.AutoAddPolicy())  # type: ignore[attr-defined]
	client.connect(
		hostname=host,
		port=int(port),
		username=username,
		password=password,
		look_for_keys=False,
		allow_agent=False,
		timeout=timeout,
		banner_timeout=timeout,
		auth_timeout=timeout,
	)
	return client


def _run_ssh(client, cmd: str, *, timeout: int) -> tuple[int, str, str]:
	stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
	_ = stdin
	out = stdout.read().decode(errors="replace")
	err = stderr.read().decode(errors="replace")
	code = stdout.channel.recv_exit_status()
	return int(code), out, err


def _quote_remote(cmd: str) -> str:
	# Quote a command for a remote shell invoked like: ssh host "<cmd>"
	return cmd.replace("\\", "\\\\").replace('"', '\\"')


def _run_on_vm_via_main(
	client,
	*,
	target_ip: str,
	cmd: str,
	timeout: int,
	main_ip: str,
	hop_user: str,
	strict_host_key_checking: bool,
) -> tuple[int, str, str]:
	if target_ip == main_ip:
		return _run_ssh(client, cmd, timeout=timeout)

	strict_opt = "yes" if strict_host_key_checking else "no"
	wrapped = (
		"ssh "
		"-o BatchMode=yes "
		"-o ConnectTimeout=10 "
		f"-o StrictHostKeyChecking={strict_opt} "
		f"{shlex.quote(hop_user + '@' + target_ip)} "
		f"\"{_quote_remote(cmd)}\""
	)
	return _run_ssh(client, wrapped, timeout=timeout)


def _discover_vm_ips(client, *, config_path: str, timeout: int) -> list[str]:
	cmd = f"cat {shlex.quote(config_path)}"
	code, out, err = _run_ssh(client, cmd, timeout=timeout)
	if code != 0:
		raise RuntimeError(
			f"Failed to read VM mapping from {config_path} (exit {code}). stderr: {err.strip()}"
		)
	return _extract_vm_hosts_from_mapping(out)


def _discover_vm_ip_by_keyword(client, *, config_path: str, timeout: int, keyword: str) -> str | None:
	cmd = f"cat {shlex.quote(config_path)}"
	code, out, err = _run_ssh(client, cmd, timeout=timeout)
	if code != 0:
		raise RuntimeError(
			f"Failed to read VM mapping from {config_path} (exit {code}). stderr: {err.strip()}"
		)
	matches = _extract_vm_by_keyword(out, keyword)
	return matches[0] if matches else None


def _parse_df_p(output: str) -> list[MountUsage]:
	mounts: list[MountUsage] = []
	lines = [ln.rstrip() for ln in (output or "").splitlines() if ln.strip()]
	if not lines:
		return mounts

	# Skip header if present
	if "filesystem" in lines[0].lower() and "mounted" in lines[0].lower():
		lines = lines[1:]

	for ln in lines:
		# df -P columns: Filesystem 1024-blocks Used Available Capacity Mounted on
		parts = ln.split()
		if len(parts) < 6:
			continue
		filesystem = parts[0]
		capacity = parts[4]
		mountpoint = parts[5]
		m = re.match(r"^(\d+)%$", capacity)
		if not m:
			continue
		mounts.append(
			MountUsage(filesystem=filesystem, mountpoint=mountpoint, percent_used=int(m.group(1)))
		)
	return mounts


def _get_mounts_over_threshold(
	client,
	*,
	target_ip: str,
	threshold: int,
	timeout: int,
	main_ip: str,
	hop_user: str,
	strict_host_key_checking: bool,
) -> list[MountUsage]:
	cmd = "df -P -x tmpfs -x devtmpfs"
	try:
		code, out, err = _run_on_vm_via_main(
			client,
			target_ip=target_ip,
			cmd=cmd,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
	except Exception as e:
		raise RuntimeError(f"df failed on {target_ip}: {e}")
	if code != 0:
		# Some df versions may not support -x; fallback
		cmd2 = "df -P"
		try:
			code2, out2, err2 = _run_on_vm_via_main(
				client,
				target_ip=target_ip,
				cmd=cmd2,
				timeout=timeout,
				main_ip=main_ip,
				hop_user=hop_user,
				strict_host_key_checking=strict_host_key_checking,
			)
		except Exception as e:
			raise RuntimeError(f"df fallback failed on {target_ip}: {e}")
		if code2 != 0:
			raise RuntimeError(
				f"df failed on {target_ip} (exit {code2}). stderr: {(err2 or err).strip()}"
			)
		mounts = _parse_df_p(out2)
	else:
		mounts = _parse_df_p(out)

	return [m for m in mounts if m.percent_used >= int(threshold)]


def _get_root_used_bytes(
	client,
	*,
	target_ip: str,
	timeout: int,
	main_ip: str,
	hop_user: str,
	strict_host_key_checking: bool,
) -> int | None:
	cmd = "df -P /"
	code, out, err = _run_on_vm_via_main(
		client,
		target_ip=target_ip,
		cmd=cmd,
		timeout=timeout,
		main_ip=main_ip,
		hop_user=hop_user,
		strict_host_key_checking=strict_host_key_checking,
	)
	if code != 0:
		return None
	lines = [ln.rstrip() for ln in (out or "").splitlines() if ln.strip()]
	if not lines:
		return None
	if "filesystem" in lines[0].lower() and "mounted" in lines[0].lower():
		lines = lines[1:]
	if not lines:
		return None
	parts = lines[0].split()
	if len(parts) < 6:
		return None
	try:
		used_kb = int(parts[2])
		return used_kb * 1024
	except Exception:
		return None


def collect_root_usages(
	*,
	main_ip: str,
	username: str,
	password: str,
	port: int,
	config_path: str,
	timeout: int,
	hop_user: str,
	strict_host_key_checking: bool,
) -> list[tuple[str, int]]:
	client = _ssh_connect_main(
		host=main_ip, username=username, password=password, port=port, timeout=timeout
	)
	try:
		vm_ips = _discover_vm_ips(client, config_path=config_path, timeout=timeout)
		all_targets = [main_ip] + [ip for ip in vm_ips if ip != main_ip]
		out: list[tuple[str, int]] = []
		for ip in all_targets:
			used_bytes = _get_root_used_bytes(
				client,
				target_ip=ip,
				timeout=timeout,
				main_ip=main_ip,
				hop_user=hop_user,
				strict_host_key_checking=strict_host_key_checking,
			)
			if used_bytes is not None:
				out.append((ip, used_bytes))
		return out
	finally:
		try:
			client.close()
		except Exception:
			pass


def _get_top_dirs_for_mount(
	client,
	*,
	target_ip: str,
	mountpoint: str,
	timeout: int,
	main_ip: str,
	hop_user: str,
	strict_host_key_checking: bool,
	limit: int,
) -> list[str]:
	# -x: stay on same filesystem, -h: human sizes, -d 1: 1 level deep
	# sort biggest first; keep top N
	cmd = (
		f"du -xhd 1 {shlex.quote(mountpoint)} 2>/dev/null | sort -hr | head -n {int(limit)}"
	)
	try:
		code, out, _err = _run_on_vm_via_main(
			client,
			target_ip=target_ip,
			cmd=cmd,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
	except Exception:
		return []
	if code != 0:
		return []
	return [ln.rstrip() for ln in out.splitlines() if ln.strip()]


def _dig_deeper_root(
	client,
	*,
	target_ip: str,
	timeout: int,
	main_ip: str,
	hop_user: str,
	strict_host_key_checking: bool,
	limit: int,
) -> list[str]:
	"""For root filesystem, dig deeper to find actual space consuming directories."""
	results = []
	
	# First level: get top dirs at /
	cmd1 = f"cd / && du -hs */ 2>/dev/null | sort -hr | head -n {int(limit)}"
	try:
		code1, out1, _err1 = _run_on_vm_via_main(
			client,
			target_ip=target_ip,
			cmd=cmd1,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
	except Exception:
		return []
	
	if code1 != 0:
		return []
	
	lines = [ln.rstrip() for ln in out1.splitlines() if ln.strip()]
	if not lines:
		return []
	
	# Add first level results
	results.append("Root level (/):")  
	for ln in lines[:limit]:
		results.append(f"  {ln}")
	
	# For the top 2 biggest directories at /, dig one level deeper
	for ln in lines[:2]:
		parts = ln.split(None, 1)
		if len(parts) < 2:
			continue
		dir_name = parts[1].rstrip('/')
		
		# Skip common system dirs that are expected to be large
		if dir_name in ['proc', 'sys', 'dev', 'run']:
			continue
		
		# Dig deeper into this directory
		cmd2 = f"cd /{shlex.quote(dir_name)} && du -hs */ 2>/dev/null | sort -hr | head -n 3"
		try:
			code2, out2, _err2 = _run_on_vm_via_main(
				client,
				target_ip=target_ip,
				cmd=cmd2,
				timeout=timeout,
				main_ip=main_ip,
				hop_user=hop_user,
				strict_host_key_checking=strict_host_key_checking,
			)
		except Exception:
			continue
		
		if code2 == 0 and out2.strip():
			results.append(f"\n  Inside /{dir_name}/:")
			for sub_ln in out2.splitlines():
				if sub_ln.strip():
					results.append(f"    {sub_ln.rstrip()}")
	
	return results


def check_db_table_space(
	*,
	main_ip: str,
	username: str,
	password: str,
	port: int,
	db_vm_ip: str,
	timeout: int,
	hop_user: str,
	strict_host_key_checking: bool,
	oracle_path: str = "/mcp/data/oracle/databases/dbotn/data/ORACLE",
) -> DBTableFinding | None:
	"""Check Oracle database table space usage on DB VM."""
	client = _ssh_connect_main(
		host=main_ip, username=username, password=password, port=port, timeout=timeout
	)
	try:
		# Run du -h on the Oracle data directory to get human-readable sizes
		cmd = f"du -h {shlex.quote(oracle_path)}/* 2>/dev/null | sort -hr"
		code, out, err = _run_on_vm_via_main(
			client,
			target_ip=db_vm_ip,
			cmd=cmd,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
		
		if code != 0:
			return None
		
		# Parse output: each line is "size\tpath"
		table_sizes: list[tuple[str, str]] = []
		for line in out.splitlines():
			line = line.strip()
			if not line:
				continue
			parts = line.split(None, 1)
			if len(parts) == 2:
				size, path = parts
				# Extract just the filename from the path
				filename = path.split("/")[-1]
				table_sizes.append((filename, size))
		
		# Get total size of the directory
		cmd_total = f"du -sh {shlex.quote(oracle_path)} 2>/dev/null"
		code_total, out_total, _ = _run_on_vm_via_main(
			client,
			target_ip=db_vm_ip,
			cmd=cmd_total,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
		
		total_size = "Unknown"
		if code_total == 0 and out_total.strip():
			parts = out_total.strip().split(None, 1)
			if parts:
				total_size = parts[0]
		
		return DBTableFinding(
			vm_ip=db_vm_ip,
			oracle_path=oracle_path,
			table_sizes=table_sizes,
			total_size=total_size,
		)
	finally:
		try:
			client.close()
		except Exception:
			pass


def check_pinot_folder_size(
	*,
	main_ip: str,
	username: str,
	password: str,
	port: int,
	pm_vm_ip: str,
	timeout: int,
	hop_user: str,
	strict_host_key_checking: bool,
	folder_path: str = "/mcp/data/ws-tsdb/server/index/",
) -> PinotFolderFinding | None:
	client = _ssh_connect_main(
		host=main_ip, username=username, password=password, port=port, timeout=timeout
	)
	try:
		cmd = f"du -sh {shlex.quote(folder_path)} 2>/dev/null"
		code, out, _ = _run_on_vm_via_main(
			client,
			target_ip=pm_vm_ip,
			cmd=cmd,
			timeout=timeout,
			main_ip=main_ip,
			hop_user=hop_user,
			strict_host_key_checking=strict_host_key_checking,
		)
		if code != 0 or not out.strip():
			return None
		parts = out.strip().split(None, 1)
		size = parts[0] if parts else "Unknown"
		return PinotFolderFinding(vm_ip=pm_vm_ip, folder_path=folder_path, size=size)
	finally:
		try:
			client.close()
		except Exception:
			pass


def _write_pinot_growth_excel(pinot_finding: PinotFolderFinding, *, excel_path: str) -> str:
	_require_openpyxl()
	from openpyxl import Workbook, load_workbook  # type: ignore

	date_str = datetime.now().strftime("%Y-%m-%d")
	if os.path.exists(excel_path):
		wb = load_workbook(excel_path)
		ws = wb.active
	else:
		wb = Workbook()
		ws = wb.active
		ws.title = "Pinot Folder Growth"
		ws.append(["Date", "Pinot Folder Size"])

	# Check last recorded value to avoid duplicates
	last_size = None
	last_date = None
	if ws.max_row >= 2:
		last_date = ws.cell(row=ws.max_row, column=1).value
		last_size = ws.cell(row=ws.max_row, column=2).value
		last_date = _normalize_date(last_date)
		last_size = str(last_size) if last_size is not None else ""

	if last_size == str(pinot_finding.size):
		return (
			f"Pinot folder data already recorded for {date_str}; no changes detected. "
			f"File: {excel_path}"
		)

	ws.append([date_str, pinot_finding.size])
	wb.save(excel_path)
	return f"Pinot folder data written to Excel: {excel_path}"


def collect_findings(
	*,
	main_ip: str,
	username: str,
	password: str,
	port: int,
	config_path: str,
	threshold: int,
	timeout: int,
	hop_user: str,
	strict_host_key_checking: bool,
	topn: int,
) -> list[VmFinding]:
	client = _ssh_connect_main(
		host=main_ip, username=username, password=password, port=port, timeout=timeout
	)
	try:
		vm_ips = _discover_vm_ips(client, config_path=config_path, timeout=timeout)
		# Ensure main is checked too
		all_targets = [main_ip] + [ip for ip in vm_ips if ip != main_ip]

		findings: list[VmFinding] = []
		for ip in all_targets:
			mounts = _get_mounts_over_threshold(
				client,
				target_ip=ip,
				threshold=threshold,
				timeout=timeout,
				main_ip=main_ip,
				hop_user=hop_user,
				strict_host_key_checking=strict_host_key_checking,
			)
			top_dirs: dict[str, list[str]] = {}
			for m in mounts:
				# For root filesystem, dig deeper to find actual space issues
				if m.mountpoint == "/":
					top_dirs[m.mountpoint] = _dig_deeper_root(
						client,
						target_ip=ip,
						timeout=timeout,
						main_ip=main_ip,
						hop_user=hop_user,
						strict_host_key_checking=strict_host_key_checking,
						limit=topn,
					)
				else:
					top_dirs[m.mountpoint] = _get_top_dirs_for_mount(
						client,
						target_ip=ip,
						mountpoint=m.mountpoint,
						timeout=timeout,
						main_ip=main_ip,
						hop_user=hop_user,
						strict_host_key_checking=strict_host_key_checking,
						limit=topn,
					)
			findings.append(
				VmFinding(vm_ip=ip, mounts_over_threshold=mounts, mount_top_dirs=top_dirs)
			)
	finally:
		try:
			client.close()
		except Exception:
			pass


def _print_report(findings: Iterable[VmFinding], *, threshold: int) -> int:
	findings = list(findings)
	if not findings:
		print(f"OK: No filesystems are >= {threshold}% used.")
		return 0

	print(f"VMs with disk usage >= {threshold}%:\n")
	for f in findings:
		print(f"=== {f.vm_ip} ===")
		for m in f.mounts_over_threshold:
			print(f"- {m.mountpoint} ({m.filesystem}): {m.percent_used}%")
			top = f.mount_top_dirs.get(m.mountpoint) or []
			if top:
				for ln in top:
					print(f"    {ln}")
			else:
				print("    (top folders unavailable)")
		print("")
	return 2


def _render_report_lines(findings: Iterable[VmFinding], *, threshold: int) -> list[tuple[str, str]]:
	"""Returns (style, text) tuples.

	Styles: header, ok, warn, dim, error, normal
	"""
	findings = list(findings)
	out: list[tuple[str, str]] = []

	if not findings:
		out.append(("ok", f"OK: No filesystems are >= {threshold}% used.\n"))
		return out

	out.append(("header", "=" * 80 + "\n"))
	out.append(("header", "  DISK SPACE REPORT\n"))
	out.append(("header", "=" * 80 + "\n\n"))
	out.append(("warn", f"Found {len(findings)} VM(s) with filesystems >= {threshold}% used:\n\n"))
	
	for idx, f in enumerate(findings, 1):
		out.append(("header", f"\n[{idx}] VM: {f.vm_ip}\n"))
		out.append(("header", "-" * 80 + "\n"))
		
		for m in f.mounts_over_threshold:
			out.append(("warn", f"\n  ⚠ Mount Point: {m.mountpoint}\n"))
			out.append(("normal", f"     Filesystem: {m.filesystem}\n"))
			out.append(("warn", f"     Usage: {m.percent_used}% (Threshold: {threshold}%)\n"))
			
			top = f.mount_top_dirs.get(m.mountpoint) or []
			if top:
				out.append(("dim", f"\n     Top space consumers:\n"))
				for ln in top:
					out.append(("dim", f"       • {ln}\n"))
			else:
				out.append(("dim", "\n     (top folders unavailable)\n"))
	
	out.append(("header", "\n" + "=" * 80 + "\n"))
	out.append(("ok", f"Report completed for {len(findings)} VM(s)\n"))
	return out


def _render_db_report_lines(db_finding: DBTableFinding | None) -> list[tuple[str, str]]:
	"""Returns (style, text) tuples for DB table space findings.

	Styles: header, ok, warn, dim, error, normal
	"""
	out: list[tuple[str, str]] = []

	if not db_finding:
		out.append(("ok", "OK: No DB table space check was performed.\n"))
		return out

	out.append(("header", "\n═══ DATABASE TABLE SPACE REPORT ═══\n\n"))
	out.append(("normal", f"Total Size: {db_finding.total_size}\n\n"))

	if not db_finding.table_sizes:
		out.append(("warn", "⚠ No tables found or unable to read directory.\n"))
		return out

	out.append(("header", "Table Files:\n"))
	for idx, (filename, size) in enumerate(db_finding.table_sizes, 1):
		out.append(("normal", f"  {idx}. {filename}: {size}\n"))

	return out


def _render_db_report_plain_text(db_finding: DBTableFinding | None) -> str:
	"""Returns plain text for DB table space findings (for email)."""
	if not db_finding:
		return "OK: No DB table space check was performed.\n"

	lines = []
	lines.append("\n=== DATABASE TABLE SPACE REPORT ===\n")
	lines.append(f"Total Size: {db_finding.total_size}\n\n")

	if not db_finding.table_sizes:
		lines.append("⚠ No tables found or unable to read directory.\n")
		return "".join(lines)

	lines.append("Table Files:\n")
	for idx, (filename, size) in enumerate(db_finding.table_sizes, 1):
		lines.append(f"  {idx}. {filename}: {size}\n")

	return "".join(lines)


def _write_db_growth_excel(db_finding: DBTableFinding, *, excel_path: str) -> str:
	"""Writes DB table sizes into an Excel sheet for day-over-day comparison."""
	_require_openpyxl()

	from openpyxl import Workbook, load_workbook  # type: ignore
	from openpyxl.styles import PatternFill  # type: ignore

	date_str = datetime.now().strftime("%Y-%m-%d")
	increase_fill = PatternFill(start_color="FFF9C4", end_color="FFF9C4", fill_type="solid")

	if os.path.exists(excel_path):
		wb = load_workbook(excel_path)
		ws = wb.active
	else:
		wb = Workbook()
		ws = wb.active
		ws.title = "DB Table Growth"
		ws.append(["Date", "Total Size", "Table/File", "Size"])

	# Build size maps from existing rows
	latest_value_by_name: dict[str, int] = {}
	current_date_map: dict[str, int] = {}
	rows = list(ws.iter_rows(min_row=2, values_only=True))
	if rows:
		for row in rows:
			prev_date, _total, name, size = row
			if not prev_date or not name:
				continue
			prev_date_key = _normalize_date(prev_date)
			name_key = str(name)
			bytes_val = _size_to_bytes(str(size))
			latest_value_by_name[name_key] = bytes_val
			if prev_date_key == date_str:
				current_date_map[name_key] = bytes_val

	# Build current run map for duplicate detection
	new_map: dict[str, int] = {}
	if db_finding.table_sizes:
		for filename, size in db_finding.table_sizes:
			new_map[str(filename)] = _size_to_bytes(str(size))
	else:
		new_map["(no data)"] = 0

	# Skip duplicate records for same date if data is identical
	if current_date_map and new_map == current_date_map:
		return f"DB table data already recorded for {date_str}; no changes detected. File: {excel_path}"

	if db_finding.table_sizes:
		for filename, size in db_finding.table_sizes:
			ws.append([
				date_str,
				db_finding.total_size,
				filename,
				size,
			])
			try:
				prev_val = latest_value_by_name.get(filename)
				if prev_val is not None and _size_to_bytes(size) > prev_val:
					row_idx = ws.max_row
					ws.cell(row=row_idx, column=3).fill = increase_fill
					ws.cell(row=row_idx, column=4).fill = increase_fill
			except Exception:
				pass
	else:
		ws.append([
			date_str,
			db_finding.total_size,
			"(no data)",
			"",
		])

	wb.save(excel_path)
	return f"DB table data written to Excel: {excel_path}"


def _write_vm_disk_used_excel(usages: list[tuple[str, int]], *, excel_path: str) -> str:
	"""Append VM root filesystem usage and highlight >1GB increase."""
	_require_openpyxl()

	from openpyxl import Workbook, load_workbook  # type: ignore
	from openpyxl.styles import PatternFill  # type: ignore

	date_str = datetime.now().strftime("%Y-%m-%d")
	increase_fill = PatternFill(start_color="FFE0B2", end_color="FFE0B2", fill_type="solid")

	if os.path.exists(excel_path):
		wb = load_workbook(excel_path)
		ws = wb.active
	else:
		wb = Workbook()
		ws = wb.active
		ws.title = "VM Disk Usage"
		ws.append(["Date", "VM IP", "Root Used"])

	# Latest recorded usage per VM
	latest_by_vm: dict[str, int] = {}
	latest_date_by_vm: dict[str, str] = {}
	existing_rows: set[tuple[str, str, str]] = set()
	rows = list(ws.iter_rows(min_row=2, values_only=True))
	for row in rows:
		prev_date, vm_ip, used_val = row
		if not vm_ip:
			continue
		date_key = _normalize_date(prev_date)
		vm_key = str(vm_ip)
		used_str = str(used_val) if used_val is not None else ""
		bytes_val = _size_to_bytes(used_str)
		used_norm = _bytes_to_gb_str(bytes_val)
		existing_rows.add((date_key, vm_key, used_norm))
		latest_by_vm[vm_key] = bytes_val
		latest_date_by_vm[vm_key] = date_key

	for vm_ip, used_bytes in usages:
		used_str = _bytes_to_gb_str(used_bytes)
		vm_key = str(vm_ip)
		# Skip exact duplicate rows
		if (date_str, vm_key, used_str) in existing_rows:
			continue

		prev_val = latest_by_vm.get(vm_key)
		prev_date = latest_date_by_vm.get(vm_key)
		increase = prev_val is not None and (used_bytes - prev_val) > (1024 ** 3)

		# Only append if date changed or increase > 1GB on same date
		if prev_date == date_str and not increase:
			continue

		ws.append([
			date_str,
			vm_key,
			used_str,
		])
		if increase:
			row_idx = ws.max_row
			ws.cell(row=row_idx, column=2).fill = increase_fill

		# Update trackers for this run
		existing_rows.add((date_str, vm_key, used_str))
		latest_by_vm[vm_key] = used_bytes
		latest_date_by_vm[vm_key] = date_str

	# If no new rows were added, return a no-change message
	if ws.max_row == len(rows) + 1:
		return (
			f"VM file system usage data already recorded for {date_str}; "
			f"no changes detected. File: {excel_path}"
		)

	wb.save(excel_path)
	return f"VM disk usage written to Excel: {excel_path}"


def _plot_vm_disk_usage(excel_path: str, *, output_path: str) -> str:
	_require_openpyxl()
	_require_matplotlib()
	from openpyxl import load_workbook  # type: ignore

	if not os.path.exists(excel_path):
		return f"VM disk usage plot skipped (missing {excel_path})"

	wb = load_workbook(excel_path)
	ws = wb.active
	rows = list(ws.iter_rows(min_row=2, values_only=True))
	if not rows:
		return "VM disk usage plot skipped (no data)"

	data_by_vm: dict[str, list[tuple[str, int]]] = {}
	for date_val, vm_ip, used_val in rows:
		if not vm_ip or used_val is None:
			continue
		date_str = _normalize_date(date_val)
		used_bytes = _size_to_bytes(str(used_val))
		data_by_vm.setdefault(str(vm_ip), []).append((date_str, used_bytes))

	if not data_by_vm:
		return "VM disk usage plot skipped (no parsable data)"

	def _labelize(points: list[tuple[str, int]]) -> list[str]:
		counts: dict[str, int] = {}
		labels: list[str] = []
		for date_str, _ in points:
			counts[date_str] = counts.get(date_str, 0) + 1
			idx = counts[date_str]
			labels.append(f"{date_str} #{idx}" if counts[date_str] > 1 else date_str)
		return labels

	plt.figure(figsize=(10, 6))
	for vm_ip, points in data_by_vm.items():
		points_sorted = sorted(points, key=lambda x: x[0])
		dates = _labelize(points_sorted)
		values_gb = [p[1] / (1024 ** 3) for p in points_sorted]
		plt.plot(dates, values_gb, marker="o", label=vm_ip)
	plt.title("VM Root Usage (GB)")
	plt.xlabel("Date")
	plt.ylabel("GB")
	plt.xticks(rotation=45, ha="right")
	plt.legend(fontsize=8)
	plt.tight_layout()
	plt.savefig(output_path)
	plt.close()
	return f"VM disk usage plot saved: {output_path}"


def _plot_db_table_growth(excel_path: str, *, output_path: str) -> str:
	_require_openpyxl()
	_require_matplotlib()
	from openpyxl import load_workbook  # type: ignore

	if not os.path.exists(excel_path):
		return f"DB table usage plot skipped (missing {excel_path})"

	wb = load_workbook(excel_path)
	ws = wb.active
	rows = list(ws.iter_rows(min_row=2, values_only=True))
	if not rows:
		return "DB table usage plot skipped (no data)"

	series_by_name: dict[str, list[tuple[str, int]]] = {}
	for date_val, _total_size, name, size in rows:
		if not date_val or not name or size is None:
			continue
		date_str = _normalize_date(date_val)
		series_by_name.setdefault(str(name), []).append(
			(date_str, _size_to_bytes(str(size)))
		)

	if not series_by_name:
		return "DB table usage plot skipped (no parsable data)"

	def _labelize(points: list[tuple[str, int]]) -> list[str]:
		counts: dict[str, int] = {}
		labels: list[str] = []
		for date_str, _ in points:
			counts[date_str] = counts.get(date_str, 0) + 1
			idx = counts[date_str]
			labels.append(f"{date_str} #{idx}" if counts[date_str] > 1 else date_str)
		return labels

	plt.figure(figsize=(12, 6))
	for name, points in series_by_name.items():
		points_sorted = sorted(points, key=lambda x: x[0])
		dates = _labelize(points_sorted)
		values_gb = [p[1] / (1024 ** 3) for p in points_sorted]
		plt.plot(dates, values_gb, marker="o", label=name)
	plt.title("DB Table/File Size (GB) by Date")
	plt.xlabel("Date")
	plt.ylabel("GB")
	plt.xticks(rotation=45, ha="right")
	plt.legend(fontsize=8)
	plt.tight_layout()
	plt.savefig(output_path)
	plt.close()
	return f"DB table usage plot saved: {output_path}"


def _plot_pinot_growth(excel_path: str, *, output_path: str) -> str:
	_require_openpyxl()
	_require_matplotlib()
	from openpyxl import load_workbook  # type: ignore

	if not os.path.exists(excel_path):
		return f"Pinot growth plot skipped (missing {excel_path})"

	wb = load_workbook(excel_path)
	ws = wb.active
	rows = list(ws.iter_rows(min_row=2, values_only=True))
	if not rows:
		return "Pinot growth plot skipped (no data)"

	points: list[tuple[str, int]] = []
	for date_val, size_val in rows:
		if not date_val or size_val is None:
			continue
		date_str = _normalize_date(date_val)
		bytes_val = _size_to_bytes(str(size_val))
		points.append((date_str, bytes_val))

	if not points:
		return "Pinot growth plot skipped (no parsable data)"

	points_sorted = sorted(points, key=lambda x: x[0])
	counts: dict[str, int] = {}
	labels: list[str] = []
	for date_str, _ in points_sorted:
		counts[date_str] = counts.get(date_str, 0) + 1
		idx = counts[date_str]
		labels.append(f"{date_str} #{idx}" if counts[date_str] > 1 else date_str)
	dates = labels
	values_gb = [p[1] / (1024 ** 3) for p in points_sorted]
	plt.figure(figsize=(10, 6))
	plt.plot(dates, values_gb, marker="o")
	plt.title("Pinot Folder Growth (GB)")
	plt.xlabel("Date")
	plt.ylabel("GB")
	plt.xticks(rotation=45, ha="right")
	plt.tight_layout()
	plt.savefig(output_path)
	plt.close()
	return f"Pinot growth plot saved: {output_path}"


def _render_report_plain_text(findings: Iterable[VmFinding], *, threshold: int) -> str:
	return "".join(text for _style, text in _render_report_lines(findings, threshold=threshold))


def _split_emails(value: str) -> list[str]:
	items = []
	for token in re.split(r"[;,\s]+", (value or "").strip()):
		token = token.strip()
		if token:
			items.append(token)
	# unique while preserving order
	seen: set[str] = set()
	out: list[str] = []
	for x in items:
		if x.lower() in seen:
			continue
		seen.add(x.lower())
		out.append(x)
	return out


def send_report_via_smtp(
	*,
	to_emails: list[str],
	subject: str,
	body: str,
	smtp_host: str,
	smtp_port: int,
	smtp_user: str,
	smtp_password: str,
	from_email: str | None = None,
	starttls: bool = True,
) -> None:
	if not to_emails:
		raise RuntimeError("No recipient email provided.")
	if not smtp_host:
		raise RuntimeError("Missing SMTP host.")
	if not smtp_user:
		raise RuntimeError("Missing SMTP username.")
	if not smtp_password:
		raise RuntimeError("Missing SMTP password.")

	msg = EmailMessage()
	msg["Subject"] = subject
	msg["From"] = from_email or smtp_user
	msg["To"] = ", ".join(to_emails)
	msg.set_content(body)

	context = ssl.create_default_context()
	with smtplib.SMTP(smtp_host, int(smtp_port), timeout=30) as server:
		server.ehlo()
		if starttls:
			server.starttls(context=context)
			server.ehlo()
		server.login(smtp_user, smtp_password)
		server.send_message(msg)


def run_gui() -> int:
	tk, ttk, messagebox = _safe_import_tkinter()
	if tk is None:
		print("Tkinter is not available in this Python installation.", file=sys.stderr)
		return 2

	root = tk.Tk()
	root.title("VM Space Checker")
	root.geometry("980x720")

	outer = tk.Frame(root, bg="#f3f6ff")
	outer.pack(fill="both", expand=True)

	banner = tk.Frame(outer, bg="#0f766e")
	banner.pack(fill="x")
	tk.Label(
		banner,
		text="Disk Space Checker (Main VM + all mapped VMs)",
		fg="white",
		bg="#0f766e",
		font=("Segoe UI", 14, "bold"),
		padx=12,
		pady=10,
	).pack(anchor="w")

	content = tk.Frame(outer, bg="#f3f6ff")
	content.pack(fill="both", expand=True, padx=12, pady=10)
	content.grid_columnconfigure(0, weight=0)
	content.grid_columnconfigure(1, weight=1, minsize=420)
	content.grid_rowconfigure(0, weight=1)

	left = tk.Frame(content, bg="#f3f6ff")
	left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

	right = tk.Frame(content, bg="#f3f6ff")
	right.grid(row=0, column=1, sticky="nsew")
	right.grid_rowconfigure(0, weight=1)

	form = tk.Frame(left, bg="#f3f6ff")
	form.pack(fill="x", padx=0, pady=0)

	def add_row(r: int, label: str, widget):
		tk.Label(form, text=label, bg="#f3f6ff", fg="#111827", font=("Segoe UI", 10)).grid(
			row=r, column=0, sticky="w", padx=(0, 10), pady=6
		)
		widget.grid(row=r, column=1, sticky="we", pady=6)

	form.grid_columnconfigure(1, weight=1)

	ip_var = tk.StringVar()
	port_var = tk.StringVar(value="22")
	user_var = tk.StringVar(value="root")
	pass_var = tk.StringVar()
	config_var = tk.StringVar(value=CONFIG_DEFAULT)
	threshold_var = tk.StringVar(value="70")
	timeout_var = tk.StringVar(value="30")
	hop_user_var = tk.StringVar(value="root")
	topn_var = tk.StringVar(value="3")

	# Email
	send_email_var = tk.BooleanVar(value=False)
	email_to_var = tk.StringVar()
	smtp_host_var = tk.StringVar(value="smtp.office365.com")
	smtp_port_var = tk.StringVar(value="587")
	smtp_user_var = tk.StringVar()
	smtp_pass_var = tk.StringVar()
	smtp_from_var = tk.StringVar()

	add_row(0, "Main VM IP / Host", tk.Entry(form, textvariable=ip_var, font=("Segoe UI", 10)))
	add_row(1, "SSH Port", tk.Entry(form, textvariable=port_var, font=("Segoe UI", 10)))
	add_row(2, "Username", tk.Entry(form, textvariable=user_var, font=("Segoe UI", 10)))
	add_row(3, "Password", tk.Entry(form, textvariable=pass_var, show="*", font=("Segoe UI", 10)))
	add_row(4, "Mapping file path on main VM", tk.Entry(form, textvariable=config_var, font=("Segoe UI", 10)))
	add_row(5, "Usage threshold (%)", tk.Entry(form, textvariable=threshold_var, font=("Segoe UI", 10)))
	add_row(6, "Timeout (seconds)", tk.Entry(form, textvariable=timeout_var, font=("Segoe UI", 10)))
	add_row(7, "Hop SSH user (main -> other VMs)", tk.Entry(form, textvariable=hop_user_var, font=("Segoe UI", 10)))
	add_row(8, "Top N directories per mount", tk.Entry(form, textvariable=topn_var, font=("Segoe UI", 10)))


	tk.Label(
		form,
		text="Email (optional)",
		bg="#f3f6ff",
		fg="#0f172a",
		font=("Segoe UI", 11, "bold"),
	).grid(row=10, column=0, sticky="w", pady=(10, 0))

	# Email fields - store widgets for show/hide
	email_fields = []
	
	def create_email_field(r: int, label: str, var, show=None):
		lbl = tk.Label(form, text=label, bg="#f3f6ff", fg="#111827", font=("Segoe UI", 10))
		ent = tk.Entry(form, textvariable=var, font=("Segoe UI", 10))
		if show:
			ent.config(show=show)
		email_fields.append((lbl, ent, r))
		return ent
	
	create_email_field(11, "To (email id)", email_to_var)
	create_email_field(12, "SMTP host", smtp_host_var)
	create_email_field(13, "SMTP port", smtp_port_var)
	create_email_field(14, "SMTP username", smtp_user_var)
	create_email_field(15, "SMTP password", smtp_pass_var, show="*")
	create_email_field(16, "From (optional)", smtp_from_var)
	
	def toggle_email_fields():
		if send_email_var.get():
			# Show email fields
			for lbl, ent, r in email_fields:
				lbl.grid(row=r, column=0, sticky="w", padx=(0, 10), pady=6)
				ent.grid(row=r, column=1, sticky="we", pady=6)
		else:
			# Hide email fields
			for lbl, ent, r in email_fields:
				lbl.grid_forget()
				ent.grid_forget()

	tk.Checkbutton(
		form,
		text="Send report via email (Teams channel email works)",
		variable=send_email_var,
		command=toggle_email_fields,
		bg="#f3f6ff",
		fg="#111827",
		activebackground="#f3f6ff",
		font=("Segoe UI", 10),
	).grid(row=10, column=1, sticky="w", pady=(10, 0))
	
	# Hide email fields initially
	toggle_email_fields()

	# DB Table Space Check section
	tk.Label(
		form,
		text="DB Table Space Check (optional)",
		bg="#f3f6ff",
		fg="#0f172a",
		font=("Segoe UI", 11, "bold"),
	).grid(row=17, column=0, sticky="w", pady=(10, 0))

	check_db_var = tk.BooleanVar(value=False)
	db_vm_ip_var = tk.StringVar()
	oracle_path_var = tk.StringVar(value="/mcp/data/oracle/databases/dbotn/data/ORACLE")

	db_fields = []
	
	def create_db_field(r: int, label: str, var):
		lbl = tk.Label(form, text=label, bg="#f3f6ff", fg="#111827", font=("Segoe UI", 10))
		ent = tk.Entry(form, textvariable=var, font=("Segoe UI", 10))
		db_fields.append((lbl, ent, r))
		return ent
	
	create_db_field(18, "Oracle data path", oracle_path_var)
	
	def toggle_db_fields():
		if check_db_var.get():
			# Show DB fields
			for lbl, ent, r in db_fields:
				lbl.grid(row=r, column=0, sticky="w", padx=(0, 10), pady=6)
				ent.grid(row=r, column=1, sticky="we", pady=6)
		else:
			# Hide DB fields
			for lbl, ent, r in db_fields:
				lbl.grid_forget()
				ent.grid_forget()

	tk.Checkbutton(
		form,
		text="Check DB table space usage",
		variable=check_db_var,
		command=toggle_db_fields,
		bg="#f3f6ff",
		fg="#111827",
		activebackground="#f3f6ff",
		font=("Segoe UI", 10),
	).grid(row=17, column=1, sticky="w", pady=(10, 0))
	
	# Hide DB fields initially
	toggle_db_fields()

	# Pinot Folder Growth section
	tk.Label(
		form,
		text="Pinot Folder Growth (optional)",
		bg="#f3f6ff",
		fg="#0f172a",
		font=("Segoe UI", 11, "bold"),
	).grid(row=20, column=0, sticky="w", pady=(10, 0))

	check_pinot_var = tk.BooleanVar(value=False)
	pinot_path_var = tk.StringVar(value="/mcp/data/ws-tsdb/server/index/")

	pinot_fields = []

	def create_pinot_field(r: int, label: str, var):
		lbl = tk.Label(form, text=label, bg="#f3f6ff", fg="#111827", font=("Segoe UI", 10))
		ent = tk.Entry(form, textvariable=var, font=("Segoe UI", 10))
		pinot_fields.append((lbl, ent, r))
		return ent

	create_pinot_field(21, "Pinot folder path", pinot_path_var)


	def toggle_pinot_fields():
		if check_pinot_var.get():
			for lbl, ent, r in pinot_fields:
				lbl.grid(row=r, column=0, sticky="w", padx=(0, 10), pady=6)
				ent.grid(row=r, column=1, sticky="we", pady=6)
		else:
			for lbl, ent, r in pinot_fields:
				lbl.grid_forget()
				ent.grid_forget()

	tk.Checkbutton(
		form,
		text="Check Pinot folder growth",
		variable=check_pinot_var,
		command=toggle_pinot_fields,
		bg="#f3f6ff",
		fg="#111827",
		activebackground="#f3f6ff",
		font=("Segoe UI", 10),
	).grid(row=20, column=1, sticky="w", pady=(10, 0))

	# Hide Pinot fields initially
	toggle_pinot_fields()

	status_var = tk.StringVar(value="Ready")
	status_lbl = tk.Label(
		left,
		textvariable=status_var,
		bg="#f3f6ff",
		fg="#0f172a",
		font=("Segoe UI", 10, "bold"),
	)
	status_lbl.pack(anchor="w", padx=0, pady=(6, 0))

	actions = tk.Frame(left, bg="#f3f6ff")
	actions.pack(fill="x", padx=0, pady=(10, 8))

	# Output
	out_frame = tk.Frame(right, bg="#f3f6ff")
	out_frame.pack(fill="both", expand=True, padx=0, pady=0)
	out_frame.grid_columnconfigure(0, weight=1)
	out_frame.grid_rowconfigure(0, weight=1)

	output = tk.Text(
		out_frame,
		wrap="none",
		bg="#0b1220",
		fg="#e5e7eb",
		insertbackground="#e5e7eb",
		font=("Consolas", 10),
		relief="solid",
		bd=1,
	)
	output.grid(row=0, column=0, sticky="nsew")
	yscroll = ttk.Scrollbar(out_frame, orient="vertical", command=output.yview)
	yscroll.grid(row=0, column=1, sticky="ns")
	xscroll = ttk.Scrollbar(out_frame, orient="horizontal", command=output.xview)
	xscroll.grid(row=1, column=0, sticky="ew")
	output.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)

	output.tag_configure("header", foreground="#93c5fd")
	output.tag_configure("ok", foreground="#86efac")
	output.tag_configure("warn", foreground="#fca5a5")
	output.tag_configure("dim", foreground="#cbd5e1")
	output.tag_configure("error", foreground="#fb7185")
	output.tag_configure("normal", foreground="#e5e7eb")

	q: Queue = Queue()
	running = {"value": False}

	def set_status(text: str, color: str | None = None):
		status_var.set(text)
		status_lbl.configure(fg=(color or "#0f172a"))

	def clear_output():
		output.configure(state="normal")
		output.delete("1.0", "end")
		output.configure(state="disabled")

	def append(styled_lines: list[tuple[str, str]]):
		output.configure(state="normal")
		for style, text in styled_lines:
			output.insert("end", text, style)
		output.see("end")
		output.configure(state="disabled")

	def worker(payload: dict):
		try:
			def log_step(message: str) -> None:
				q.put(("log", message))

			email_cfg = payload.pop("__email", None)
			db_cfg = payload.pop("__db_check", None)
			pinot_cfg = payload.pop("__pinot_check", None)
			log_step("Collecting VM disk usage findings...")
			findings = collect_findings(**payload)

			vm_disk_status = None
			vm_plot_status = None
			try:
				log_step("Collecting VM root usage history...")
				root_usages = collect_root_usages(
					main_ip=payload["main_ip"],
					username=payload["username"],
					password=payload["password"],
					port=payload["port"],
					config_path=payload["config_path"],
					timeout=payload["timeout"],
					hop_user=payload["hop_user"],
					strict_host_key_checking=payload["strict_host_key_checking"],
				)
				if root_usages:
					excel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vm_disk_used.xlsx")
					vm_disk_status = _write_vm_disk_used_excel(root_usages, excel_path=excel_path)
					try:
						plot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vm_disk_usage.png")
						vm_plot_status = _plot_vm_disk_usage(excel_path, output_path=plot_path)
					except Exception as e:
						vm_plot_status = f"VM disk usage plot failed: {e}"
			except Exception as e:
				vm_disk_status = f"VM disk usage export failed: {e}"

			db_finding = None
			excel_status = None
			db_plot_status = None
			if db_cfg and db_cfg.get("enabled"):
				log_step("Collecting DB table usage...")
				if not db_cfg.get("db_vm_ip"):
					client = _ssh_connect_main(
						host=payload["main_ip"],
						username=payload["username"],
						password=payload["password"],
						port=payload["port"],
						timeout=payload["timeout"],
					)
					try:
						db_vm_ip = _discover_vm_ip_by_keyword(
							client,
							config_path=payload["config_path"],
							timeout=payload["timeout"],
							keyword="database",
						)
						if not db_vm_ip:
							raise RuntimeError("DB VM IP not found in mapping (keyword: database)")
						db_cfg["db_vm_ip"] = db_vm_ip
					finally:
						try:
							client.close()
						except Exception:
							pass

				db_finding = check_db_table_space(
					main_ip=payload["main_ip"],
					username=payload["username"],
					password=payload["password"],
					port=payload["port"],
					db_vm_ip=db_cfg["db_vm_ip"],
					timeout=payload["timeout"],
					hop_user=payload["hop_user"],
					strict_host_key_checking=payload["strict_host_key_checking"],
					oracle_path=db_cfg.get("oracle_path", "/mcp/data/oracle/databases/dbotn/data/ORACLE"),
				)
				if db_finding:
					try:
						excel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db_file_growth.xlsx")
						excel_status = _write_db_growth_excel(db_finding, excel_path=excel_path)
						try:
							plot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "db_table_growth.png")
							db_plot_status = _plot_db_table_growth(excel_path, output_path=plot_path)
						except Exception as e:
							db_plot_status = f"DB table usage plot failed: {e}"
					except Exception as e:
						excel_status = f"Excel export failed: {e}"

			pinot_status = None
			pinot_plot_status = None
			if pinot_cfg and pinot_cfg.get("enabled"):
				log_step("Collecting Pinot folder usage...")
				if not pinot_cfg.get("pm_vm_ip"):
					client = _ssh_connect_main(
						host=payload["main_ip"],
						username=payload["username"],
						password=payload["password"],
						port=payload["port"],
						timeout=payload["timeout"],
					)
					try:
						pm_vm_ip = _discover_vm_ip_by_keyword(
							client,
							config_path=payload["config_path"],
							timeout=payload["timeout"],
							keyword="pm-kafka",
						)
						if not pm_vm_ip:
							raise RuntimeError("PM VM IP not found in mapping (keyword: pm-kafka)")
						pinot_cfg["pm_vm_ip"] = pm_vm_ip
					finally:
						try:
							client.close()
						except Exception:
							pass

				pinot_finding = check_pinot_folder_size(
					main_ip=payload["main_ip"],
					username=payload["username"],
					password=payload["password"],
					port=payload["port"],
					pm_vm_ip=pinot_cfg["pm_vm_ip"],
					timeout=payload["timeout"],
					hop_user=payload["hop_user"],
					strict_host_key_checking=payload["strict_host_key_checking"],
					folder_path=pinot_cfg.get("folder_path", "/mcp/data/ws-tsdb/server/index/"),
				)
				if pinot_finding:
					try:
						excel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pinot_folder_growth.xlsx")
						pinot_status = _write_pinot_growth_excel(pinot_finding, excel_path=excel_path)
						try:
							plot_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pinot_folder_growth.png")
							pinot_plot_status = _plot_pinot_growth(excel_path, output_path=plot_path)
						except Exception as e:
							pinot_plot_status = f"Pinot growth plot failed: {e}"
					except Exception as e:
						pinot_status = f"Pinot export failed: {e}"

			email_status = None
			if email_cfg and email_cfg.get("send"):
				log_step("Sending email report...")
				to_list = _split_emails(email_cfg.get("to", ""))
				threshold = int(payload.get("threshold", 70))
				subject = email_cfg.get("subject") or f"VM Space Checker report ({payload.get('main_ip')})"
				body = _render_report_plain_text(findings, threshold=threshold)
				if db_finding:
					body += "\n\n" + _render_db_report_plain_text(db_finding)
				send_report_via_smtp(
					to_emails=to_list,
					subject=subject,
					body=body,
					smtp_host=email_cfg.get("smtp_host", ""),
					smtp_port=int(email_cfg.get("smtp_port", 587)),
					smtp_user=email_cfg.get("smtp_user", ""),
					smtp_password=email_cfg.get("smtp_pass", ""),
					from_email=(email_cfg.get("from_email") or None),
					starttls=True,
				)
				email_status = f"Email sent to: {', '.join(to_list)}"

			q.put((
				"ok",
				(
					findings,
					db_finding,
					email_status,
					excel_status,
					vm_disk_status,
					pinot_status,
					vm_plot_status,
					db_plot_status,
					pinot_plot_status,
				),
			))
		except Exception as e:
			q.put(("err", str(e)))

	def on_run():
		if running["value"]:
			return

		main_ip = ip_var.get().strip()
		if not main_ip:
			messagebox.showerror("Missing input", "Please enter Main VM IP/Host.")
			return

		username = user_var.get().strip() or "root"
		password = pass_var.get()
		if not password:
			# Prompt if empty
			password = getpass.getpass("Main VM SSH password: ")
			pass_var.set(password)

		try:
			port = int(port_var.get().strip() or "22")
			threshold = int(threshold_var.get().strip() or "70")
			timeout = int(timeout_var.get().strip() or "30")
			topn = int(topn_var.get().strip() or "3")
			smtp_port = int(smtp_port_var.get().strip() or "587")
		except Exception:
			messagebox.showerror("Invalid input", "Port/threshold/timeout/topn must be numbers.")
			return

		clear_output()
		append([("normal", "Running checks...\n\n")])
		set_status("Running...", "#1d4ed8")
		run_btn.configure(state="disabled")
		running["value"] = True

		payload = {
			"main_ip": main_ip,
			"username": username,
			"password": password,
			"port": port,
			"config_path": config_var.get().strip() or CONFIG_DEFAULT,
			"threshold": threshold,
			"timeout": timeout,
			"hop_user": hop_user_var.get().strip() or "root",
			"strict_host_key_checking": False,
			"topn": topn,
			"__email": {
				"send": bool(send_email_var.get()),
				"to": email_to_var.get().strip(),
				"smtp_host": smtp_host_var.get().strip(),
				"smtp_port": smtp_port,
				"smtp_user": smtp_user_var.get().strip(),
				"smtp_pass": smtp_pass_var.get(),
				"from_email": smtp_from_var.get().strip(),
				"subject": f"VM Space Checker report ({main_ip}) - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
				,
			},
			"__db_check": {
				"enabled": bool(check_db_var.get()),
				"db_vm_ip": "",
				"oracle_path": oracle_path_var.get().strip() or "/mcp/data/oracle/databases/dbotn/data/ORACLE",
			},
			"__pinot_check": {
				"enabled": bool(check_pinot_var.get()),
				"pm_vm_ip": "",
				"folder_path": "/mcp/data/ws-tsdb/server/index/",
			},
		}

		t = Thread(target=worker, args=(payload,), daemon=True)
		t.start()
		root.after(250, poll)

	def poll():
		try:
			kind, payload = q.get_nowait()
		except Exception:
			if running["value"]:
				root.after(250, poll)
			return

		if kind == "log":
			append([("normal", f"{payload}\n")])
			root.after(250, poll)
			return

		running["value"] = False
		run_btn.configure(state="normal")

		if kind == "err":
			set_status("Failed", "#b91c1c")
			append([( "error", f"ERROR: {payload}\n")])
			return

		(
			findings,
			db_finding,
			email_status,
			excel_status,
			vm_disk_status,
			pinot_status,
			vm_plot_status,
			db_plot_status,
			pinot_plot_status,
		) = payload
		if findings is None:
			findings = []
		threshold = int(threshold_var.get().strip() or "70")
		lines = _render_report_lines(findings, threshold=threshold)
		clear_output()
		append(lines)
		
		# Add DB table space report if available
		if db_finding:
			db_lines = _render_db_report_lines(db_finding)
			append(db_lines)
		
		if email_status:
			append([("ok", f"\n{email_status}\n")])
		if vm_disk_status:
			append([("ok", f"\n{vm_disk_status}\n")])
		if vm_plot_status:
			append([("ok", f"\n{vm_plot_status}\n")])
		if excel_status:
			append([("ok", f"\n{excel_status}\n")])
		if db_plot_status:
			append([("ok", f"\n{db_plot_status}\n")])
		if pinot_status:
			append([("ok", f"\n{pinot_status}\n")])
		if pinot_plot_status:
			append([("ok", f"\n{pinot_plot_status}\n")])
		if not findings and not db_finding:
			set_status("Completed: OK", "#047857")
		else:
			set_status("Completed: Issues found", "#b45309")

	def on_copy():
		txt = output.get("1.0", "end")
		root.clipboard_clear()
		root.clipboard_append(txt)
		set_status("Copied output to clipboard", "#047857")

	run_btn = tk.Button(
		actions,
		text="Run",
		command=on_run,
		bg="#2563eb",
		fg="white",
		activebackground="#1d4ed8",
		activeforeground="white",
		padx=16,
		pady=8,
		font=("Segoe UI", 10, "bold"),
		relief="flat",
	)
	run_btn.pack(side="left")

	tk.Button(
		actions,
		text="Copy Output",
		command=on_copy,
		bg="#059669",
		fg="white",
		activebackground="#047857",
		activeforeground="white",
		padx=14,
		pady=8,
		font=("Segoe UI", 10, "bold"),
		relief="flat",
	).pack(side="left", padx=(10, 0))

	tk.Button(
		actions,
		text="Clear",
		command=clear_output,
		bg="#e5e7eb",
		fg="#111827",
		padx=14,
		pady=8,
		font=("Segoe UI", 10),
		relief="flat",
	).pack(side="left", padx=(10, 0))

	tk.Button(
		actions,
		text="Close",
		command=root.destroy,
		bg="#e5e7eb",
		fg="#111827",
		padx=14,
		pady=8,
		font=("Segoe UI", 10),
		relief="flat",
	).pack(side="left", padx=(10, 0))

	root.mainloop()
	return 0


def main(argv: list[str] | None = None) -> int:
	ap = argparse.ArgumentParser(
		description=(
			"Checks disk usage on a main VM and all VMs listed in container_vm_mapping.cfg. "
			"Connects to the main VM with password, then hop-SSH to other VMs (passwordless from main)."
		)
	)
	ap.add_argument("--gui", action="store_true", help="Launch a form-based GUI")
	ap.add_argument("--ip", help="Main VM IP/host to connect to")
	ap.add_argument("--port", type=int, default=22, help="SSH port for main VM")
	ap.add_argument("--user", default="root", help="SSH username for main VM")
	ap.add_argument("--password", help="SSH password for main VM (if omitted, will prompt)")
	ap.add_argument(
		"--config",
		default=CONFIG_DEFAULT,
		help=f"Path to container_vm_mapping.cfg on main VM (default: {CONFIG_DEFAULT})",
	)
	ap.add_argument(
		"--threshold",
		type=int,
		default=70,
		help="Report filesystems with percent used >= this value (default: 70)",
	)
	ap.add_argument(
		"--timeout",
		type=int,
		default=30,
		help="SSH command timeout seconds (default: 30)",
	)
	ap.add_argument(
		"--hop-user",
		default="root",
		help="Username used for hop SSH from main to other VMs (default: root)",
	)
	ap.add_argument(
		"--strict-host-key-checking",
		action="store_true",
		help="Enable StrictHostKeyChecking=yes for hop ssh (default: no)",
	)
	ap.add_argument(
		"--topn",
		type=int,
		default=3,
		help="Top N directories to show per mountpoint (default: 3)",
	)

	# Email (optional)
	ap.add_argument("--email-to", help="Send the report to this email (Teams channel email works).")
	ap.add_argument("--smtp-host", help="SMTP host (e.g., smtp.office365.com)")
	ap.add_argument("--smtp-port", type=int, default=587, help="SMTP port (default: 587)")
	ap.add_argument("--smtp-user", help="SMTP username (usually your email)")
	ap.add_argument("--smtp-password", help="SMTP password (or app password)")
	ap.add_argument("--smtp-from", help="From email (optional; defaults to smtp-user)")
	ap.add_argument("--email-subject", help="Email subject override")

	args = ap.parse_args(argv)

	if args.gui:
		return run_gui()

	if not args.ip:
		ap.error("--ip is required unless --gui is used")

	password = args.password or getpass.getpass("Main VM SSH password: ")

	try:
		findings = collect_findings(
			main_ip=args.ip,
			username=args.user,
			password=password,
			port=args.port,
			config_path=args.config,
			threshold=args.threshold,
			timeout=args.timeout,
			hop_user=args.hop_user,
			strict_host_key_checking=bool(args.strict_host_key_checking),
			topn=args.topn,
		)
	except Exception as e:
		print(f"ERROR: {e}", file=sys.stderr)
		return 1

	# Optional email
	if args.email_to:
		smtp_pass = args.smtp_password or os.environ.get("SMTP_PASSWORD")
		if not smtp_pass:
			smtp_pass = getpass.getpass("SMTP password (or app password): ")

		subject = args.email_subject or f"VM Space Checker report ({args.ip}) - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
		body = _render_report_plain_text(findings, threshold=int(args.threshold))

		try:
			send_report_via_smtp(
				to_emails=_split_emails(args.email_to),
				subject=subject,
				body=body,
				smtp_host=args.smtp_host or "",
				smtp_port=int(args.smtp_port),
				smtp_user=args.smtp_user or "",
				smtp_password=smtp_pass,
				from_email=(args.smtp_from or None),
				starttls=True,
			)
			print(f"Email sent to: {args.email_to}")
		except Exception as e:
			print(f"ERROR: Failed to send email: {e}", file=sys.stderr)
			return 1

	return _print_report(findings, threshold=args.threshold)


if __name__ == "__main__":
	raise SystemExit(main())

