# EAGLE to KiCad Migration Tools

ชุดเครื่องมือสำหรับย้ายไลบรารีและโปรเจกต์จาก **Autodesk EAGLE** ไปยัง **KiCad**
โดยไม่สูญเสีย custom attributes (MPN, tolerance, voltage rating ฯลฯ) และ technology variants
ที่ตัว import ของ KiCad ทิ้งไป

---

## ความต้องการของระบบ

- **Python 3.8+** (สำหรับรันจาก source โดยตรง)
- **KiCad 7+** (พัฒนาและทดสอบกับ KiCad 10)
- ไม่ต้องลง dependencies เพิ่มถ้าใช้ CLI (ใช้ standard library ล้วนๆ)
- ถ้าจะใช้ GUI: `customtkinter` (`pip install -r requirements-ui.txt`)

---

## วิธีใช้งาน GUI

### 1. เปิด GUI

**แบบไฟล์ .exe (ไม่ต้องติดตั้ง Python):**
เปิดไฟล์ `dist/EAGLE_to_KiCad.exe` ได้เลย

**แบบรันจาก source (ต้องมี Python):**
```bash
pip install -r requirements-ui.txt
python ui_launcher.py
```

**เมื่อเปิดมาแล้วจะเจอหน้าต่างหลัก แบ่งเป็น 2 โหมดการทำงาน:**

---

### 2. โหมด Expert — แท็บ Library Migration

ใช้สำหรับเพิ่ม custom attributes และสร้าง technology-variant symbols
จากไฟล์ EAGLE `.lbr` ไปยังไฟล์ `.kicad_sym`

#### ขั้นตอน:

1. **Add .lbr Files...** — เลือกไฟล์ `.lbr` ที่ต้องการ (เลือกหลายไฟล์ได้)
   - โปรแกรมจะตรวจสอบว่ามีไฟล์ `.kicad_sym` ชื่อเดียวกันหรือไม่
   - ถ้ามีจะแสดง ✅ ถ้าไม่มีจะแสดง ⚠️

2. **ตั้งค่าตัวเลือก (ไม่บังคับ):**
   - `Dry-run` — ทดลองรันดูว่าจะเปลี่ยนแปลงอะไรบ้าง โดยไม่เขียนไฟล์จริง
   - `Verbose` — แสดงรายละเอียดทีละ symbol
   - `Overwrite` — เขียนทับ properties ที่มีอยู่แล้ว (ค่าเริ่มต้นจะข้ามไป)
   - `Symbol map` — ไฟล์ JSON สำหรับ map ชื่อ device จาก EAGLE → ชื่อ symbol ใน KiCad
   - `FP lib table` — ไฟล์ `fp-lib-table` สำหรับ normalize ชื่อ footprint library
     (กด **Auto** เพื่อให้ค้นหาไฟล์ global โดยอัตโนมัติ)

3. **กด ▶ Run Library Migration** — เริ่มทำงาน
   - ผลลัพธ์จะแสดงแบบ real-time ในช่อง Log ด้านล่าง
   - เมื่อเสร็จจะมีหน้าต่างรายงานแสดงสรุป พร้อมปุ่ม Copy / Save as HTML

---

### 3. โหมด Expert — แท็บ Project Remapping

ใช้สำหรับเปลี่ยนเส้นทาง symbol ใน schematic ที่ import จาก EAGLE
ให้ชี้ไปยัง shared libraries ที่ migrate แล้ว พร้อมเลือก technology variant ที่ถูกต้อง

#### ขั้นตอน:

1. **Sch dir** — เลือกโฟลเดอร์ที่มีไฟล์ `.kicad_sch` (จากโปรเจกต์ที่ import เข้า KiCad แล้ว)
   - ด้านล่างจะแสดงจำนวนไฟล์ `.kicad_sch` ที่พบโดยอัตโนมัติ

2. **Lib dir** — เลือกโฟลเดอร์ที่มีไฟล์ `.kicad_sym` ที่ migrate แล้ว
   (ค่าเริ่มต้นใช้ค่าเดียวกับ Sch dir)

3. **Eagle .sch** — เลือกไฟล์ `.sch` ต้นฉบับจาก EAGLE (ใช้สำหรับจับคู่ technology variant)
   - กด **Auto** เพื่อให้ค้นหาไฟล์ `.sch` ในโฟลเดอร์เดียวกับ Sch dir โดยอัตโนมัติ

4. **ตั้งค่าตัวเลือก:**
   - `Sym lib table` / `FP lib table` — ไฟล์ตารางไลบรารี (กด Auto เพื่อค้นหา global table)
   - `Import lib` — ชื่อ import library ที่ต้องการ remap (เว้นว่างไว้ให้โปรแกรมตรวจจับเอง)
   - `Dry-run` — ทดลองรันก่อน
   - `Skip variants` — ข้ามขั้นตอนการ refine technology variant

5. **กด ▶ Run Project Remapping** — เริ่มทำงาน
   - ไฟล์ `.kicad_sch` ต้นฉบับจะถูก backup ไปยังโฟลเดอร์ `project_backup_YYYYMMDD_HHMMSS/`
   - เมื่อเสร็จจะมีรายงานแสดงจำนวน symbol ที่ถูก remap, footprint ที่ถูกเปลี่ยน,
     และจำนวน variant refinements

---

### 4. โหมด Wizard

โหมดแนะนำทีละขั้นตอน สำหรับผู้ใช้ที่ต้องการทำตาม workflow ที่ถูกต้องโดยไม่ต้องคิดเอง

**วิธีเปิด:** กดปุ่ม **✨ Wizard** ที่มุมขวาบนของหน้าต่างหลัก

#### Step 1: Migrate Libraries
- เลือกไฟล์ `.lbr`
- ตั้งค่า Dry-run และ fp-lib-table (ถ้าต้องการ)
- กด **Next →** เพื่อรัน
- รอจนเสร็จ แล้วกด **Next →** อีกครั้ง

#### Step 2: Remap Project
- ใส่ Sch dir, Lib dir, Eagle .sch
- ตั้งค่า Dry-run
- กด **Next →** เพื่อรัน
- รอจนเสร็จ แล้วกด **Next →** อีกครั้ง

#### Step 3: Finish
- แสดงขั้นตอนถัดไปที่ต้องทำใน KiCad:
  1. Tools → Update Symbols from Library
  2. Tools → Update PCB from Schematic
- สามารถกด **View Library Report** / **View Project Report** เพื่อดูรายงาน

---

### 5. การตั้งค่าอื่นๆ ใน GUI

| ปุ่ม/ฟีเจอร์ | คำอธิบาย |
|-------------|----------|
| **ธีม (☀/☾/☯)** | สลับระหว่าง Light / Dark / System ที่มุมขวาบน |
| **Clear Log** | ล้างข้อความในช่อง Log |
| **Copy Log** | คัดลอกข้อความ Log ไปยัง Clipboard |
| **Copy to Clipboard** | ในหน้ารายงาน — คัดลอก HTML report ไปวางที่อื่นได้ |
| **Save as HTML...** | บันทึกรายงานเป็นไฟล์ `.html` |

GUI จะจำค่าที่ใช้ล่าสุด (path ต่างๆ, ขนาดหน้าต่าง, ธีม) โดยอัตโนมัติผ่านไฟล์
`~/.eagle-to-kicad/config.json`

---

## ขั้นตอนหลังรัน GUI เสร็จ (ใน KiCad)

หลังจากรัน Library Migration และ Project Remapping แล้ว:
1. เปิดโปรเจกต์ใน KiCad
2. **Tools → Update Symbols from Library** (เลือก update all)
3. เซฟ schematic
4. เปิด PCB
5. **Tools → Update PCB from Schematic**
   - **ต้องติ๊ก** "Re-link footprints to schematic symbols based on their reference designators"
   - **ต้องไม่ติ๊ก** "Replace footprints with those specified by symbols"

---

## การใช้ CLI สำหรับผู้ที่ต้องการ

### Library Migration (`eagle_kicad_library.py`)

```bash
python eagle_kicad_library.py LBR_FILE KICAD_SYM_FILE    # ทีละไฟล์
python eagle_kicad_library.py -b                          # ทำทีเดียวทุกไฟล์ในโฟลเดอร์
python eagle_kicad_library.py -b --dry-run                # ทดลองรัน
python eagle_kicad_library.py -b --fp-lib-table PATH      # ระบุ fp-lib-table
```

| Option | ความหมาย |
|--------|----------|
| `-b`, `--batch` | ประมวลผลทุก `.lbr` ในโฟลเดอร์ปัจจุบัน |
| `--fp-lib-table` | ระบุ path ของ `fp-lib-table` (ค่าเริ่มต้น: global table) |
| `--symbol-map` | ไฟล์ JSON map ชื่อ EAGLE → KiCad |
| `--dry-run` | ทดลองรัน ไม่เขียนไฟล์ |
| `-v`, `--verbose` | แสดง log ทีละ symbol |
| `-e`, `--errors-only` | แสดงเฉพาะ error และ summary |
| `--overwrite` | เขียนทับ properties ที่มีอยู่แล้ว |

### Project Remapping (`eagle_kicad_project.py`)

```bash
python eagle_kicad_project.py                              # variants on (default)
python eagle_kicad_project.py --no-variants                # remap อย่างเดียว
python eagle_kicad_project.py --dry-run                    # ทดลองรัน
```

| Option | ความหมาย |
|--------|----------|
| `--sch-dir` | โฟลเดอร์ที่มี `.kicad_sch` (ค่าเริ่มต้น: โฟลเดอร์ปัจจุบัน) |
| `--lib-dir` | โฟลเดอร์ที่มี `.kicad_sym` ที่ migrate แล้ว |
| `--sym-lib-table` / `--fp-lib-table` | ระบุ path lib-table |
| `--import-lib` | ชื่อ import library ที่ต้องการ remap (ค่าเริ่มต้น: auto-detect) |
| `--eagle-sch` | path ไปยังไฟล์ EAGLE `.sch` |
| `--no-variants` | ข้ามการ refine technology variant |
| `--dry-run` | ทดลองรัน ไม่เขียนไฟล์ |

---

## ข้อควรทราบและข้อจำกัด

- หลังจากรัน Project Remapping แล้ว **ต้อง**รัน **Tools → Update Symbols from Library** ใน KiCad
- ถ้า symbol ชื่อซ้ำกันในหลาย library โปรแกรมจะรายงานว่า ambiguous และปล่อยไว้ไม่เปลี่ยน
- สคริปต์แก้ไขไฟล์ `.kicad_sym` โดยตรง (in-place) — ควร backup ก่อนรันครั้งแรก
- **GND pin offset:** GND จาก EAGLE มี pin ที่ (0, 2.54) แต่ KiCad's `power:GND` มี pin ที่ (0, 0)
  วิธีแก้: สร้าง GND symbol ใน migrated library ของตัวเองที่มี pin geometry แบบ EAGLE
  แล้วเปลี่ยนค่าใน `SYMBOL_OVERRIDES` ใน `eagle_kicad_project.py`

---

## License

MIT License — ดูรายละเอียดใน [LICENSE](LICENSE)

Copyright © 2026 Neighborhood Circuits
