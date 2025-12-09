# ==============================================
# RAIL-MADAD COMPLAINT CLASSIFICATION MODEL
# Full Training + Testing + Train-Test Split
# ==============================================

import pandas as pd
import re
import nltk
from nltk.corpus import stopwords
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report

# -------------------------
# STEP 1: Load Dataset
# -------------------------

df = pd.read_csv(r"C:\Users\HP\Downloads\rail-madad complaints.csv")
   # <-- your dataset
print("Dataset Loaded Successfully!\n")
print(df.head())

# -------------------------
# STEP 2: Clean Text
# -------------------------

nltk.download("stopwords")
stop = set(stopwords.words("english"))

def clean_text(text):
    text = str(text).lower()
    text = re.sub(r"[^a-z ]", " ", text)
    text = " ".join([word for word in text.split() if word not in stop])
    return text

df["cleaned_text"] = df["complaint_text"].apply(clean_text)

# -------------------------
# STEP 3: Select Features & Label
# -------------------------

X = df["cleaned_text"]         # complaint text
y = df["department"]           # target label to classify

# -------------------------
# STEP 4: Convert Text to Numbers (TF-IDF)
# -------------------------

tfidf = TfidfVectorizer(max_features=5000)
X_tfidf = tfidf.fit_transform(X)

# -------------------------
# STEP 5: Train-Test Split
# -------------------------

X_train, X_test, y_train, y_test = train_test_split(
    X_tfidf, y, test_size=0.2, random_state=42
)

print("\nTrain-Test Split Done!")
print("Training Samples:", X_train.shape[0])
print("Testing Samples:", X_test.shape[0])

# -------------------------
# STEP 6: Train Model
# -------------------------

model = LogisticRegression(max_iter=600)
model.fit(X_train, y_train)

print("\nModel Training Completed!")

# -------------------------
# STEP 7: Evaluate Model
# -------------------------

y_pred = model.predict(X_test)

print("\n=========== MODEL ACCURACY ===========")
print("Accuracy:", accuracy_score(y_test, y_pred))

print("\n=========== CLASSIFICATION REPORT ===========")
print(classification_report(y_test, y_pred))
