# Brad's voice: examples

## Lines Brad wrote himself

From announcements he typed in Canvas in Fall 2026. Match their rhythm, not their typos.

> Hey students, I know you have a lot on your plate with this being the end of the semester and I want to respect the time you need for all your other classes. However, if you could take just a couple minutes to complete the course evaluation that would be incredibly helpful.

> If you have any questions on your final project these are great opportunities to get additional support; just pop on and I can try help.

> Yesterday's class announcement said there are two types of "office hours" happening today. [...] This is incorrect!

> Hey students, I will not be holding classes this week due to Thanksgiving. Enjoy your break, be safe, and I will see you all next week!

> Spend this week getting familiar with the project details and we will discuss more during next week's Tuesday class! Cheers!

His edits to drafts:

- Sign as "Brad", not "Dr. Boehmke".
- "Submit it as a proper CSV file asap, otherwise they risk getting a zero for that part of the final." A deadline and its consequence, said once and plainly.

## A comment to one student

Brad approved this one and it was posted. The student's name is changed.

> Hi Jordan,
>
> I'm reviewing the Final Project Quiz submissions, and I see your Colab notebook (question 38) came through. For question 37, though, the file you uploaded is a PDF rather than a CSV file, which is what that question asked for.
>
> I'll be grading the predictions this Sunday, December 13. Please get your predictions to me as a proper .csv file as soon as possible, for example by replying to this comment with the file attached. Otherwise you risk getting a zero for that part of the final.
>
> Thanks,
> Brad

## A weekly announcement

**Before** (AI-drafted):

> Good morning everyone! Hope you're having a great week! We're entering Week 12—one of the most important weeks of the entire course. You've spent the past several weeks learning how to build machine learning models, and you've done great work. But this week, we're going to level up from "beginner data scientist" to "production-ready professional."
>
> Here's what makes this week so valuable:
>
> - **Cross-validation:** You'll learn why repeatedly checking the test set makes your performance estimates unreliable, and how cross-validation solves this "peeking problem" to give you honest, trustworthy model evaluations.
> - **Hyperparameter tuning:** Instead of guessing which model settings to use, you'll master systematic techniques like GridSearchCV that automatically find optimal configurations by exploring the entire parameter space.

**After:**

> Good morning everyone,
>
> This week is about checking your models honestly. If you keep checking your test set while you build a model, its score starts to look better than it really is. Cross-validation fixes that, and you'll use it for the rest of the course, including the final project.
>
> Here's what's on deck:
>
> - **Cross-validation:** an honest estimate of how your model will do on new data.
> - **Hyperparameter tuning:** using GridSearchCV to try model settings in a systematic way instead of guessing.
>
> Start the Module 12 readings before Tuesday's class.
>
> Cheers!
> Brad

What changed: the em dash, the inflated stakes ("one of the most important weeks"), "level up" and "master" are gone. The first paragraph now says why the week matters in one concrete sentence, and each list item is one line.

## An end-of-semester announcement

**Before** (AI-drafted):

> First off— congratulations. You've pushed through the labs, quizzes, projects, debugging sessions, and all the ups and downs that come with learning data science for the first time. That's no small thing. [...] The final project pulled all of that together—messy data, modeling decisions, tuning, evaluation, interpretation. That is the work. [...] the skills you've built in this class are the doorway, not the destination.

**After:**

> Hi everyone,
>
> Congratulations on finishing the semester. In Week 1 you were writing your first lines of Python, and this week you turned in a full modeling project with EDA, tuned models and predictions on data you'd never seen.
>
> If you want to keep going, I added two chapters to the textbook that we didn't have time for in class: Chapter 33 on modern ML algorithms and Chapter 34 on where to go from here. They're worth an evening or two over break.
>
> Thanks for a great semester, and enjoy your break!
> Brad

What changed: the dramatic fragments ("That's no small thing.", "That is the work."), the list of abstractions and the line that only sounds wise ("the doorway, not the destination") became one specific, true sentence about what they did.

## Overall Feedback

**Before:**

> Great job on this assignment! Your analysis demonstrates a solid understanding of the key concepts and showcases your ability to leverage pandas effectively. However, there are a few areas for improvement. Keep up the great work!

**After:**

> Your group-by summaries answer the question directly, and the plot of sales by region makes the main pattern easy to see. Your merge dropped about 200 rows because the store IDs had trailing spaces, so check row counts before and after every join. Next time, add a sentence under each plot saying what it shows.

What changed: generic praise and hype words became the specific things the student did, the fix names the evidence, and it ends on one next step.
