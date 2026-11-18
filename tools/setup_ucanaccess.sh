#!/usr/bin/env bash
# Downloads the UCanAccess JDBC driver (+ its 4 dependencies) from Maven Central
# into lib/ucanaccess/. Needed only on Linux/macOS to write MS Access files.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p lib/ucanaccess
M=https://repo1.maven.org/maven2
for jar in \
  net/sf/ucanaccess/ucanaccess/5.0.1/ucanaccess-5.0.1.jar \
  com/healthmarketscience/jackcess/jackcess/4.0.1/jackcess-4.0.1.jar \
  org/hsqldb/hsqldb/2.5.0/hsqldb-2.5.0.jar \
  org/apache/commons/commons-lang3/3.8.1/commons-lang3-3.8.1.jar \
  commons-logging/commons-logging/1.2/commons-logging-1.2.jar
do
  f="lib/ucanaccess/$(basename "$jar")"
  [ -f "$f" ] || curl -fsSL -o "$f" "$M/$jar"
  echo "ok  $f"
done
