"""Test script to verify the new email report format"""
import sys
sys.path.insert(0, r'C:\Daily_Mail_Automation')

from orchestrator.api.background_tasks import generate_html_report

# Sample test data
test_results = {
    'SHR253120831': [
        {
            'command': 'uptime',
            'output': '12:22:10 up 30 days, 1:05, 4 users, load average: 12.48, 20.56, 21.18',
            'error': '',
            'success': True,
            'exit_code': 0
        },
        {
            'command': 'ws.sh -v',
            'output': '25.12.0-6244251126-Kaveri',
            'error': '',
            'success': True,
            'exit_code': 0
        },
        {
            'command': 'ws.sh -ha status',
            'output': '''Current Site(NOC) | Companion Site(DRC)
ACTIVE | STANDBY''',
            'error': '',
            'success': True,
            'exit_code': 0
        }
    ]
}

# Generate HTML
html_output = generate_html_report('test-run-123', test_results)

# Save to file for inspection
with open(r'C:\Daily_Mail_Automation\test_output.html', 'w', encoding='utf-8') as f:
    f.write(html_output)

# Check for old styled elements (should NOT exist)
old_elements = [
    'class="server-block"',
    'class="server-header"',
    'background: #1c1e21',
    'background: #2f3136',
    'class="info-panel"',
    'class="dashboard-grid"',
    'class="metric-item"',
    'class="progress-bar"',
    'gradient',
    '#00d9ff',
    'box-shadow'
]

# Check for new simple elements (should exist)
new_elements = [
    'background: #ffffff',
    'border: 1px solid #dddddd',
    'Orchestrator Execution Report',
    '<th style="width: 30%;">Command</th>',
    '<th style="width: 70%;">Output</th>'
]

print("=" * 80)
print("EMAIL FORMAT VERIFICATION TEST")
print("=" * 80)

print("\n❌ CHECKING FOR OLD STYLED ELEMENTS (should be ABSENT):")
found_old = []
for element in old_elements:
    if element in html_output:
        found_old.append(element)
        print(f"  ⚠️  FOUND (BAD): {element}")
    else:
        print(f"  ✅ NOT FOUND (GOOD): {element}")

print("\n✅ CHECKING FOR NEW SIMPLE ELEMENTS (should be PRESENT):")
found_new = []
for element in new_elements:
    if element in html_output:
        found_new.append(element)
        print(f"  ✅ FOUND (GOOD): {element}")
    else:
        print(f"  ❌ NOT FOUND (BAD): {element}")

print("\n" + "=" * 80)
print("RESULT:")
print("=" * 80)
if len(found_old) == 0 and len(found_new) == len(new_elements):
    print("✅ SUCCESS! New simple table format is active!")
    print("   - No old styled boxes found")
    print("   - All new simple table elements present")
elif len(found_old) > 0:
    print(f"❌ FAILED! Found {len(found_old)} old styled elements still in code")
    print("   - Backend may be using cached code")
else:
    print(f"⚠️  PARTIAL! Missing {len(new_elements) - len(found_new)} new elements")

print("\nHTML output saved to: C:\\Daily_Mail_Automation\\test_output.html")
print("Open this file in a browser to see the actual email format.")
print("=" * 80)
