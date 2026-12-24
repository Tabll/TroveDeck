import { translatedLabels } from './i18n.ts'
export const billingLabels: Record<string,string> = translatedLabels({
 active:'有效',expired:'已到期',grace:'宽限期',billing_retry:'扣款重试中',paused:'已暂停',revoked:'已撤销',
 paid:'已支付',partially_refunded:'部分退款',refunded:'已退款',created:'待支付',creating:'正在创建',ready:'待支付',
 unknown:'结果待核对',canceled:'已取消',queued:'排队中',retry:'等待重试',processing:'处理中',processed:'已处理',
 needs_review:'待人工核对',sent:'已发送',sending:'发送中',pending:'待确认',failed:'未完成',not_dispatched:'未发送',
})
export const billingLabel = (value:string) => billingLabels[value] || value
export function sandboxDestination(value:string): string | undefined {
 try {const url=new URL(value);if(url.protocol==='https:'&&!url.username&&!url.password&&!url.port&&['sandbox.pay.paddle.io','sandbox-pay.paddle.io','sandbox-customer-portal.paddle.com','apps.apple.com'].includes(url.hostname))return url.href} catch { /* Never navigate to a provider-controlled arbitrary URL. */ }
 return undefined
}
