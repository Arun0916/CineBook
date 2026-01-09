from django import forms

class SignupForm(forms.Form):
    username = forms.CharField(max_length=100)
    mobile = forms.CharField(max_length=15, required=False)
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput)
    confirm_password = forms.CharField(widget=forms.PasswordInput)

    def clean(self):
        cleaned_data = super().clean()
        pwd = cleaned_data.get("password")
        cpwd = cleaned_data.get("confirm_password")

        if pwd != cpwd:
            raise forms.ValidationError("Passwords do not match")


