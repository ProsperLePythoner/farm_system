"""Authenticated demonstration endpoints; these are not farm workflows."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.template import loader

from .forms import NameForm


@login_required
def testing(request):
    template = loader.get_template("testing/tests.html")
    return HttpResponse(template.render({
        'name': 'Prosper.dev'
    }, request))


@login_required
def say_hello(request, name):
    return HttpResponse(f"Hello, {name}. How are ya? 😊")


@login_required
def get_name(request):
    # if this is a POST request we need to process the form data
    if request.method == "POST":
        # create a form instance and populate it with data from the request:
        form = NameForm(request.POST)
        # check whether it's valid:
        if form.is_valid():
            # process the data in form.cleaned_data as required
            # ...
            # redirect to a new URL:
            user_name = form.cleaned_data['your_name']
            return HttpResponseRedirect(f"testing/{user_name}/")

    # if a GET (or any other method) we'll create a blank form
    else:
        form = NameForm()

    return render(request, "name_form.html", {"form": form})
