✅ **specprism: no unexplained blocking changes**

| severity | unexplained | explained | suppressed |
|---|---:|---:|---:|
| breaking | 0 | 4 | 0 |
| warning | 0 | 2 | 0 |
| info | 4 | 4 | 2 |

### `api`

**breaking**

- ✅ **added** `api:schemas/Payment/properties/state`
  > status renamed to state; same lifecycle values, no clash with HTTP status.
  <sub>know-how: status-renamed</sub>
- ✅ **removed** `api:schemas/Payment/properties/status`
  > status renamed to state; same lifecycle values, no clash with HTTP status.
  <sub>know-how: status-renamed</sub>
- ✅ **modified** `api:schemas/PaymentMethod` · type: `object` → `null` (type: object → BankTransfer | CardPayment | DigitalWallet)
  > Breaking. The merged-fields object allowed invalid requests (card_number and iban together) that failed only at runtime; oneOf enforces exactly one payment method at validation.
  > Note: v1 merged card and bank fields into one object; v2 is oneOf(CardPayment | BankTransfer | DigitalWallet). SDK: PaymentMethod.
  <sub>know-how: payment-method-oneof</sub>
- ✅ **removed** `api:schemas/PaymentMethod/properties`
  > Breaking. The merged-fields object allowed invalid requests (card_number and iban together) that failed only at runtime; oneOf enforces exactly one payment method at validation.
  > Note: v1 merged card and bank fields into one object; v2 is oneOf(CardPayment | BankTransfer | DigitalWallet). SDK: PaymentMethod.
  <sub>know-how: payment-method-oneof</sub>

**warning**

- ✅ **modified** `api:schemas/Money/properties/amount` · minimum: `null` → `0.01`
  > minimum 0.01 added: zero-value payments caused downstream processor errors and are now rejected at validation.
  <sub>know-how: amount-minimum</sub>
- ✅ **modified** `api:schemas/PaymentStatus` · enum: `["completed", "failed", "pending", "processing"]` → `["completed", "disputed", "failed", "pending", "processing", "refunded"]`
  > Two new terminal states, refunded and disputed. Existing values unchanged.
  <sub>know-how: payment-status-values</sub>

<details><summary><b>info</b> (8)</summary>

- ℹ️ **modified** `api` · info.version: `1.0.0` → `2.0.0`
- ℹ️ **added** `api:schemas/BankTransfer`
- ℹ️ **added** `api:schemas/CardPayment`
- ℹ️ **added** `api:schemas/DigitalWallet`
- ✅ **modified** `api:schemas/Money/properties/amount` · doc: `Decimal amount. Must be positive.` → `Decimal amount. Must be greater than zero.`
  > minimum 0.01 added: zero-value payments caused downstream processor errors and are now rejected at validation.
  <sub>know-how: amount-minimum</sub>
- ✅ **added** `api:schemas/Payment/properties/failure_reason`
  > New optional, nullable field, set when a payment failed or is disputed.
  <sub>know-how: failure-reason</sub>
- ✅ **modified** `api:schemas/PaymentMethod` · doc: `Payment method details. Either card fields (card_number, card_expiry) or bank…` → `Payment method. Exactly one format must be provided per payment. Replaces the…`
  > Breaking. The merged-fields object allowed invalid requests (card_number and iban together) that failed only at runtime; oneOf enforces exactly one payment method at validation.
  > Note: v1 merged card and bank fields into one object; v2 is oneOf(CardPayment | BankTransfer | DigitalWallet). SDK: PaymentMethod.
  <sub>know-how: payment-method-oneof</sub>
- ✅ **added** `api:schemas/PaymentMethod/oneOf`
  > Breaking. The merged-fields object allowed invalid requests (card_number and iban together) that failed only at runtime; oneOf enforces exactly one payment method at validation.
  > Note: v1 merged card and bank fields into one object; v2 is oneOf(CardPayment | BankTransfer | DigitalWallet). SDK: PaymentMethod.
  <sub>know-how: payment-method-oneof</sub>

</details>
