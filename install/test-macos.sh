#!/bin/bash
# Offline. Only write explicit test data to a private temporary folder.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/macos.sh"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/saibo-test.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

reject() {
  if ("$@") >/dev/null 2>&1; then
    echo "Expected rejection from $1" >&2
    exit 1
  fi
}

[[ $(select_arch Darwin arm64 0 1 15) == arm64 ]]
[[ $(select_arch Darwin x86_64 1 0 15) == arm64 ]]
[[ $(select_arch Darwin x86_64 0 1 26) == arm64 ]]
[[ $(select_arch Darwin x86_64 0 0 15) == x86_64 ]]
reject select_arch Darwin x86_64 0 0 14
reject select_arch Linux x86_64 0 0 15
reject select_arch Darwin unknown 0 0 26
reject select_arch Darwin x86_64 '?' 0 15
echo 'PASS native ARM / Rosetta / Intel / unsupported hosts'

# Newer releases may only have a Windows installer. Test both pages,
# semantic ordering, unrelated files and a non-published build.
fixture() {
  /usr/bin/perl -MJSON::PP - "$1" <<'PERL'
use strict;
use warnings;
my $kind = shift;
sub release {
  my ($v, @targets) = @_;
  my @assets;
  for my $target (@targets) {
    my $name = "SaiboStudio-$v-$target";
    for my $ext ('', '.sha256') {
      push @assets, {
        name => "$name$ext", state => 'uploaded',
        browser_download_url => "https://github.com/Dalalala-art/saibo-dagongzai/releases/download/v$v/$name$ext",
        digest => 'sha256:' . (($ext ? 'b' : 'a') x 64)
      };
    }
  }
  return { tag_name => "v$v", draft => 0, prerelease => 0, assets => \@assets };
}
my @platforms = ('macOS-arm64.dmg', 'macOS-x86_64.dmg');
my $current = release('1.2.0', @platforms);
my $beta = release('2.0.0', @platforms);
$beta->{prerelease} = 1;
my $draft = release('3.0.0', @platforms);
$draft->{draft} = 1;
my $assets = $current->{assets};
if ($kind eq 'missing') { splice @$assets, 1, 1; }
if ($kind eq 'foreign') { $assets->[0]{browser_download_url} = 'https://example.org/wrong'; }
if ($kind eq 'digest') { delete $assets->[0]{digest}; }
if ($kind eq 'duplicate') { push @$assets, $assets->[0]; }
my @list = ($current, $beta, $draft, release('1.1.0', 'Windows-x64-Setup.exe'), release('1.0.9', @platforms));
if ($kind eq 'versions') { push @list, release('1.10.0', @platforms); }
if ($kind eq 'empty') { @list = (release('1.9.0', 'Windows-x64-Setup.exe')); }
if ($kind eq 'first') { @list = map { release("5.0.$_", 'Windows-x64-Setup.exe') } (1..100); }
print encode_json(\@list);
PERL
}

fetch() {
  case "$1" in
    "https://api.github.com/repos/Dalalala-art/saibo-dagongzai/releases?per_page=100&page=1") fixture first > "$2" ;;
    "https://api.github.com/repos/Dalalala-art/saibo-dagongzai/releases?per_page=100&page=2") fixture valid > "$2" ;;
    *) echo "Unexpected request $1" >&2; return 1 ;;
  esac
}

for arch in arm64 x86_64; do
  result=$(resolve_release "$arch" "$scratch")
  IFS=$'\t' read -r tag name url digest sidecar <<< "$result"
  [[ $tag == v1.2.0 && $name == "SaiboStudio-1.2.0-macOS-$arch.dmg" ]]
  [[ $url == "https://github.com/$repository/releases/download/$tag/$name" ]]
  [[ $digest == "$(printf '%064d' 0 | tr 0 a)" && $sidecar == "$(printf '%064d' 0 | tr 0 b)" ]]
done
for invalid in foreign missing digest duplicate empty; do
  fixture "$invalid" > "$scratch/bad.json"
  reject release_data arm64 "$repository" "$scratch/bad.json"
done
fixture versions > "$scratch/versions.json"
result=$(release_data arm64 "$repository" "$scratch/versions.json")
[[ $result == v1.10.0$'\t'* ]]
echo 'PASS official release selection / pagination / integrity metadata'

path="$scratch/$name"
printf 'local smoke test' > "$path"
digest=$(shasum -a 256 "$path" | cut -d' ' -f1)
printf '%s  %s\n' "$digest" "$name" > "$path.sha256"
sidecar=$(shasum -a 256 "$path.sha256" | cut -d' ' -f1)
verify_pair "$path" "$digest" "$sidecar"
printf 'altered' >> "$path"
reject verify_pair "$path" "$digest" "$sidecar"
printf 'altered' >> "$path.sha256"
reject verify_pair "$path" "$digest" "$sidecar"
pgrep() { return 1; }
guard_destination "$scratch"
mkdir "$scratch/$app_name"
if message=$(guard_destination "$scratch" 2>&1); then exit 1; fi
[[ $message == *"已存在 $scratch/${app_name}。已保留原应用"* ]] || { echo "$message" >&2; exit 1; }
pgrep() { return 0; }
if message=$(guard_destination "$scratch/other" 2>&1); then exit 1; fi
[[ $message == *"工作台正在运行。"* ]] || { echo "$message" >&2; exit 1; }
echo 'PASS checksum / existing app / running project guards'
