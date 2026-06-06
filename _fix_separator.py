"""Fix the separator literal-newline issue in collector.py."""
import re

with open(r'C:\Users\Admin\Desktop\关键词推荐\collector.py', 'rb') as f:
    data = f.read()

# The problematic byte pattern: separator=" + 0x0A + ", strip=True
# Should be: separator=" + 0x5C 0x6E + ", strip=True  (i.e. \n as backslash+n)

old = b'separator="\n", strip=True'
new = b'separator="\\n", strip=True'

# Verify what we're actually working with
print(f"old bytes: {old}")
print(f"new bytes: {new}")
print(f"old hex: {old.hex()}")
print(f"new hex: {new.hex()}")
print(f"old count: {data.count(old)}")
print(f"new count: {data.count(new)}")

if data.count(old) > 0:
    data = data.replace(old, new)
    with open(r'C:\Users\Admin\Desktop\关键词推荐\collector.py', 'wb') as f:
        f.write(data)

    # Verify
    with open(r'C:\Users\Admin\Desktop\关键词推荐\collector.py', 'rb') as f:
        d2 = f.read()
    print(f"After fix - old remaining: {d2.count(old)}")
    print(f"After fix - new count: {d2.count(new)}")

    # Show the fixed location
    idx = d2.find(b'separator=')
    if idx >= 0:
        print(f"Fixed bytes: {d2[idx:idx+25]}")
        print(f"Fixed hex: {d2[idx:idx+25].hex()}")
else:
    # Show what's actually there
    idx = data.find(b'separator=')
    if idx >= 0:
        print(f"Actual bytes: {data[idx:idx+25]}")
        print(f"Actual hex: {data[idx:idx+25].hex()}")

    # Try CRLF variant
    old2 = b'separator="\r\n", strip=True'
    print(f"CRLF count: {data.count(old2)}")
