#!/bin/bash
# Compatible with the system Bash on macOS. See install/README.md.
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 077
repository=Dalalala-art/saibo-dagongzai
app_name=赛博打工崽.app
bundle_id=studio.saibo.desktop

fail() {
  printf '赛博打工崽 · %s\n' "$*" >&2
  return 1
}

select_arch() {
  local os=$1 machine=$2 translated=$3 has_arm=$4 major=$5
  if [[ $os != Darwin || ! $major =~ ^[0-9]+$ || $major -lt 15 ]]; then
    fail "此安装入口需要 macOS 15 或以上版本。"
    return 1
  fi
  case "$machine" in
    arm64) echo arm64 ;;
    x86_64)
      if [[ $translated == 1 || $has_arm == 1 ]]; then
        echo arm64
      elif [[ $translated == 0 && $has_arm == 0 ]]; then
        echo x86_64
      else
        fail "无法确认原生架构，已停止。"
      fi ;;
    *) fail "没有适配此芯片的安装包。" ;;
  esac
}

native_arch() {
  [[ $(uname -s) == Darwin ]] || { fail "仅适用于 Mac。"; return 1; }
  local os translated arm
  os=$(sw_vers -productVersion)
  translated=$(sysctl -in sysctl.proc_translated 2>/dev/null || true)
  arm=$(sysctl -in hw.optional.arm64 2>/dev/null || true)
  select_arch Darwin "$(uname -m)" "${translated:-0}" "${arm:-0}" "${os%%.*}"
}

fetch() {
  curl -q --proto '=https' --proto-redir '=https' --fail --location \
    --silent --show-error --retry 2 --connect-timeout 15 --max-time "$3" \
    --user-agent 'SaiboStudio-installer' --output "$2" "$1"
}

# Use Apple's system Perl so the installer needs no Python, jq or Homebrew.
# Read release metadata strictly as data. An incomplete newest pair is fatal.
release_data() {
  /usr/bin/perl -MJSON::PP - "$@" <<'PERL'
use strict;
use warnings;
my ($arch, $repo) = (shift, shift);
my @versions;
for my $path (@ARGV) {
  open my $file, '<:raw', $path or die "$path: $!";
  local $/;
  my $list = decode_json(<$file>);
  die "Expected GitHub release list\n" unless ref($list) eq 'ARRAY';
  if ($arch eq 'count') { print scalar @$list; exit; }
  for my $release (@$list) {
    next if $release->{draft} || $release->{prerelease};
    my $tag = $release->{tag_name} // '';
    next unless $tag =~ /\Av(\d+)\.(\d+)\.(\d+)\z/;
    my $version = "$1.$2.$3";
    my $name = "SaiboStudio-$version-macOS-$arch.dmg";
    my @pair = grep { $_->{name} eq $name || $_->{name} eq "$name.sha256" } @{$release->{assets}};
    next unless @pair;
    push @versions, { version => [split /\./, $version], tag => $tag, name => $name, assets => \@pair };
  }
}
die "No stable macOS $arch release found\n" unless @versions;
my ($best) = sort {
  $b->{version}[0] <=> $a->{version}[0] ||
  $b->{version}[1] <=> $a->{version}[1] ||
  $b->{version}[2] <=> $a->{version}[2]
} @versions;
my $url = "https://github.com/$repo/releases/download/$best->{tag}/$best->{name}";
my @hashes;
for my $suffix ('', '.sha256') {
  my @hit = grep { $_->{name} eq "$best->{name}$suffix" } @{$best->{assets}};
  die "Missing or duplicate release asset\n" unless @hit == 1;
  my $asset = $hit[0];
  die "Unverified GitHub release asset\n" unless $asset->{state} eq 'uploaded'
    && $asset->{browser_download_url} eq "$url$suffix"
    && $asset->{digest} =~ /\Asha256:([0-9a-f]{64})\z/;
  push @hashes, $1;
}
print join("\t", $best->{tag}, $best->{name}, $url, @hashes), "\n";
PERL
}

resolve_release() {
  local arch=$1 dir=$2 page=1 target count
  while :; do
    target="$dir/page-$page.json"
    fetch "https://api.github.com/repos/$repository/releases?per_page=100&page=$page" "$target" 60 || return 1
    count=$(release_data count "$repository" "$target") || return 1
    (( count < 100 )) && break
    ((page+=1))
  done
  release_data "$arch" "$repository" "$dir"/page-*.json
}

verify_pair() {
  local path=$1 expected=$2 sidecar=$3 actual
  actual=$(shasum -a 256 "$path.sha256") || return 1
  [[ ${actual%% *} == "$sidecar" ]] || { fail "校验文件摘要不符。"; return 1; }
  [[ $(cat "$path.sha256") == "$expected  ${path##*/}" ]] || { fail "发布校验值或包名不符。"; return 1; }
  actual=$(shasum -a 256 "$path") || return 1
  [[ ${actual%% *} == "$expected" ]] || { fail "DMG 摘要不符。"; return 1; }
}

mark_download() {
  # curl may omit the Internet download marker. Never remove a quarantine flag.
  if ! xattr -p com.apple.quarantine "$1" >/dev/null 2>&1; then
    xattr -w com.apple.quarantine "$(printf '0083;%x;SaiboStudio;' "$(date +%s)")" "$1"
  fi
}

verify_app() {
  local app=$1 version=$2 arch=$3 plist="$1/Contents/Info.plist"
  local binary="$1/Contents/MacOS/SaiboStudio"
  [[ -d $app && ! -L $app && -f $plist && ! -L $plist && -x $binary && ! -L $binary ]] || return 1
  [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$plist") == "$bundle_id" ]] || return 1
  [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$plist") == "$version" ]] || return 1
  [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$plist") == SaiboStudio ]] || return 1
  [[ $(file -b "$binary") == *"$arch"* ]] || return 1
  codesign --verify --strict "$app"
}

guard_destination() {
  local dir
  if pgrep -x SaiboStudio >/dev/null; then
    fail "工作台正在运行。请先保存工程并退出，安装器不会强行关闭。"
    return 1
  fi
  for dir in "$@"; do
    if [[ -e $dir/$app_name || -L $dir/$app_name ]]; then
      fail "已存在 $dir/${app_name}。已保留原应用，请先确认如何升级。"
      return 1
    fi
  done
}

cleanup() {
  if [[ -n ${mounted:-} ]]; then
    if ! hdiutil detach "$mounted" -quiet; then
      printf '请在 Finder 中推出 %s。已保留临时目录。\n' "$mounted" >&2
      return 1
    fi
  fi
  [[ -z ${stage:-} ]] || rm -rf -- "$stage"
  [[ -z ${temp:-} ]] || rm -rf -- "$temp"
}

main() {
  local mode=install arch selection tag name url digest sidecar dest path
  case "$#" in
    0) ;;
    1) case "$1" in
         --platform|--resolve) mode=$1 ;;
         *) fail "参数仅支持 --platform 或 --resolve。"; return 1 ;;
       esac ;;
    *) fail "参数过多。"; return 1 ;;
  esac
  arch=$(native_arch)
  printf 'macOS %s\n' "$arch"
  [[ $mode != --platform ]] || return 0
  if [[ $mode == install ]]; then
    [[ $EUID != 0 ]] || { fail "请以当前普通用户运行。"; return 1; }
    guard_destination /Applications "$HOME/Applications"
  fi
  temp=$(mktemp -d "${TMPDIR:-/tmp}/saibo.XXXXXXXX")
  stage='' mounted=''
  trap cleanup EXIT
  selection=$(resolve_release "$arch" "$temp")
  IFS=$'\t' read -r tag name url digest sidecar <<< "$selection"
  printf '%s\n%s\nSHA-256 %s\n' "$tag" "$url" "$digest"
  [[ $mode != --resolve ]] || return 0

  path="$temp/$name"
  fetch "$url.sha256" "$path.sha256" 60
  fetch "$url" "$path" 3600
  verify_pair "$path" "$digest" "$sidecar"
  mark_download "$path"
  mkdir "$temp/image"
  hdiutil attach -readonly -nobrowse -noautoopen -quiet -mountpoint "$temp/image" "$path"
  mounted="$temp/image"
  verify_app "$mounted/$app_name" "${tag#v}" "$arch" || { fail "应用身份、版本、架构或签名不符。"; return 1; }

  dest=/Applications
  if [[ ! -w $dest ]]; then
    dest="$HOME/Applications"
    mkdir -p "$dest"
  fi
  stage=$(mktemp -d "$dest/.saibo.XXXXXXXX")
  ditto "$mounted/$app_name" "$stage/$app_name"
  mark_download "$stage/$app_name"
  verify_app "$stage/$app_name" "${tag#v}" "$arch" || { fail "复制后校验失败。"; return 1; }
  guard_destination /Applications "$HOME/Applications"
  # Using the parent avoids nesting the new bundle inside a concurrent install.
  mv -n "$stage/$app_name" "$dest/"
  [[ ! -e $stage/$app_name && -d $dest/$app_name ]] || { fail "安装目标已被占用。"; return 1; }
  printf '已复制到 %s/%s。请在 Finder 中打开，首次运行需由 macOS 检查。\n' "$dest" "$app_name"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
