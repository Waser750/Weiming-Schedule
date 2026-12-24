import {createHash, randomUUID} from 'node:crypto'
import {mkdirSync, writeFileSync, renameSync} from 'node:fs'
import {dirname} from 'node:path'

export const digest=s=>createHash('sha256').update(s).digest('hex')
export function save(file,data){
  mkdirSync(dirname(file),{recursive:true,mode:0o700})
  const tmp=file+'.'+randomUUID()+'.tmp'
  writeFileSync(tmp,Buffer.isBuffer(data)?data:JSON.stringify(data,null,2)+'\n',{mode:0o600,flag:'wx'})
  renameSync(tmp,file)
}

export const BASE = 'https://course.pku.edu.cn';

export const LIMITS = {
  MAX_FOLDERS_PER_COURSE: 40,
  MAX_ITEMS_PER_COURSE: 1000,
  MAX_PAGES_PER_FOLDER: 10,
  MAX_FOLDER_DEPTH: 10,
  MAX_LIST_ITEMS: 2000,
  MAX_BODY_CHARS: 200000,
};

export function courseIdFromHref(href) {
  try{
    const url = new URL(href, BASE)
    if (url.origin!==BASE || !url.pathname.endsWith('/launcher'))return ''
    href=decodeURIComponent(url.href)
  }catch{return ''}
  if (/courseMain\?course_id=/i.test(href)) return '';
  const m = String(href).match(/\/launcher\?[^"']*?type=Course[^"']*?PkId\{key=(_\d+_\d+)/i);
  if (m) return m[1];
  const m2 = String(href).match(/[?&]id=PkId\{key=(_\d+_\d+)/i);
  return m2 ? m2[1] : '';
}

/** 仅删除课程代码前缀，保留学期及课程名 */
export function courseNameFromText(text) {
  return String(text || '')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^\d{4,6}-[^:：]{0,90}?[:：]\s*/, '')
    .replace(/^[\d\-*]+[:：]\s*/, '')
    .trim();
}

/** 只接受绝对日期 YYYY年M月D日（含可选时段词 + HH:MM）。相对日期一律 null，绝不猜测。 */
export function parseAbsoluteDue(raw) {
  const s = String(raw || '').replace(/\b(20\d{2})-(\d{1,2})-(\d{1,2})\b/, '$1年$2月$3日');
  const m = s.match(/(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日/);
  if (!m) return { due: null, time: null };
  const y = parseInt(m[1], 10), mo = parseInt(m[2], 10), d = parseInt(m[3], 10);
  const dt = new Date(y, mo - 1, d);
  if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) {
    return { due: null, time: null };
  }
  const due = `${y}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  let time = null;
  // 只在日期附近找 HH:MM，避免正文里别的数字被误读
  const window = s.slice(m.index + m[0].length, m.index + 80);
  const hms = window.match(/^\s*(?:星期[一二三四五六日天])?\s*(?:下午|晚上|傍晚|晚间|中午|上午|凌晨)?\s*(\d{1,2})[:：](\d{2})(?!\d)/);
  if (hms) {
    let h = parseInt(hms[1], 10), mm = parseInt(hms[2], 10);
    const before = hms[0];
    if (/下午|晚上|傍晚|晚间/.test(before)) { if (h < 12) h += 12; }
    else if (/中午/.test(before)) { if (h < 11) h += 12; }
    else if (/凌晨/.test(before)) { if (h === 12) h = 0; }
    else if (/上午/.test(before)) { if (h === 12) h = 0; }
    if (h >= 0 && h <= 23 && mm >= 0 && mm <= 59) {
      time = `${String(h).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
    }
  }
  return { due, time };
}

/** 当前学期课程筛选：优先「当前学期/本学期/Current Courses」栏目 */
export function pickCurrentTermCourses(courses) {
  const list = Array.isArray(courses) ? courses : [];
  const terms = ['当前学期', '本学期', 'Current Courses', 'Current Term'];
  const hit = list.filter((c) => terms.some((t) => (c.section || '').includes(t) || (c.name || '').includes(t)));
  if (hit.length) return { courses: hit, scope: 'current', note: '' };
  return { courses: list, scope: 'all', note: '无法识别当前学期，退回 all，需人工核对范围' };
}

export function announcementItemKey(courseId, liId, course, title, published, body) {
  if (liId) return `teaching:${courseId}:announcement:${liId}`;
  const g = digest([courseId, title, published].join('|')).slice(0, 16);
  return `teaching:${courseId}:announcement:gen:${g}`;
}

export function assignmentItemKey(courseId, contentId) {
  return `teaching:${courseId}:assignment:${contentId}`;
}
