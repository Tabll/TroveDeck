import { translatedLabels } from './i18n.ts'
export const benefitLabels: Record<string, string> = translatedLabels({ provident: '公积金', pension: '养老保险', medical: '医保' })
export const salaryStates: Record<string, string> = translatedLabels({ pending: '待确认', confirmed: '已入账', canceled: '已取消', reversed: '已冲销' })
export interface SalaryLine { name: string; amount: string }
export interface BenefitConfig {
  kind: string; employee_base: string; employer_base: string; employee_rate: string; employer_rate: string;
  employee_credit_rate: string; employer_credit_rate: string; credit_account_id: string | null;
  employee_amount_override: string | null; employer_amount_override: string | null;
}
export interface SalaryConfig {
  book_id: string; account_id: string; currency: string; base_salary: string;
  allowances: SalaryLine[]; deductions: SalaryLine[]; tax: string; benefits: BenefitConfig[];
  net_override: string | null; adjustment_note: string; note: string;
}
export function newSalary(bookId = ''): SalaryConfig {
  return { book_id: bookId, account_id: '', currency: 'CNY', base_salary: '', allowances: [], deductions: [], tax: '0', benefits: [], net_override: null, adjustment_note: '', note: '' }
}
export function newBenefit(kind: string): BenefitConfig {
  return { kind, employee_base: '0', employer_base: '0', employee_rate: '0', employer_rate: '0', employee_credit_rate: kind === 'provident' ? '100' : '0', employer_credit_rate: kind === 'provident' ? '100' : '0', credit_account_id: null, employee_amount_override: null, employer_amount_override: null }
}
