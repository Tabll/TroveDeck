import UiButton from './UiButton.vue'
import UiCheckbox from './UiCheckbox.vue'
import UiDatePicker from './UiDatePicker.vue'
import UiDialog from './UiDialog.vue'
import UiField from './UiField.vue'
import UiInput from './UiInput.vue'
import UiLoadState from './UiLoadState.vue'
import UiSelect from './UiSelect.vue'
declare module 'vue' {
  export interface GlobalComponents {
    UiButton: typeof UiButton
    UiCheckbox: typeof UiCheckbox
    UiDatePicker: typeof UiDatePicker
    UiDialog: typeof UiDialog
    UiField: typeof UiField
    UiInput: typeof UiInput
    UiLoadState: typeof UiLoadState
    UiSelect: typeof UiSelect
  }
}
export {}
